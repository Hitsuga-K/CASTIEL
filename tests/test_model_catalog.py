import hashlib
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from castiel.llm.model_downloads import ModelDownloads, ModelDownloadError, DownloadCancelled, _trusted_url
from castiel.llm.models import ModelArtifact, ModelOption, MODEL_OPTIONS


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {"Content-Length": str(len(data))}


class ModelCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "models"
        self.data = b"GGUF" + b"example model weights"
        self.artifact = ModelArtifact("fixture.gguf", len(self.data), hashlib.sha256(self.data).hexdigest())
        self.option = ModelOption("fixture", "Fixture", "", "Qwen/fixture", "a" * 40, (self.artifact,), 1)
        self.open = Mock(return_value=Response(self.data))
        self.store = ModelDownloads(self.root, self.root / "default.gguf", self.open)
        self.target = self.root / self.option.id / self.artifact.filename
        self.partial = self.target.with_name(self.target.name + ".part")
        self.target.parent.mkdir(parents=True)
        self.cancel = threading.Event()

    def test_pinned_catalog(self):
        for option in MODEL_OPTIONS:
            self.assertTrue(option.available)
            self.assertEqual(len(option.revision), 40)
            self.assertEqual(option.size_bytes, sum(x.size for x in option.artifacts))
            for artifact in option.artifacts:
                self.assertEqual(len(artifact.sha256), 64)
                self.assertTrue(_trusted_url(option.download_url(artifact)))
        self.assertFalse(_trusted_url("https://hf.co.evil.example/a"))
        self.assertFalse(_trusted_url("http://huggingface.co/a"))

    def test_explicit_download_and_no_network_on_status_or_local(self):
        self.assertEqual(self.store.status(self.option).state, "missing")
        with self.assertRaises(ModelDownloadError):
            self.store.local_path(self.option)
        self.open.assert_not_called()
        # Windows TEMP can spell the same directory using an 8.3 alias. Compare
        # existing canonical paths, retaining all byte and atomicity assertions.
        self.assertEqual(self.store.download(self.option, self.cancel).resolve(strict=True),
                         self.target.resolve(strict=True))
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertFalse(self.partial.exists())
        self.assertEqual(self.store.status(self.option).state, "installed")
        self.assertEqual(self.store.local_path(self.option, verify=True).resolve(strict=True),
                         self.target.resolve(strict=True))
        self.open.assert_called_once()

    def test_range_resume(self):
        self.partial.write_bytes(self.data[:8])
        self.open.return_value = Response(self.data[8:], 206, {
            "Content-Length": str(len(self.data)-8), "Content-Range": f"bytes 8-{len(self.data)-1}/{len(self.data)}"})
        self.assertEqual(self.store.status(self.option).state, "partial")
        self.store.download(self.option, self.cancel)
        self.assertEqual(self.open.call_args.args[0].get_header("Range"), "bytes=8-")
        self.assertEqual(self.target.read_bytes(), self.data)

    def test_cancel_keeps_partial(self):
        self.partial.write_bytes(self.data[:8])
        self.cancel.set()
        with self.assertRaises(DownloadCancelled):
            self.store.download(self.option, self.cancel)
        self.assertEqual(self.partial.read_bytes(), self.data[:8])
        self.open.assert_not_called()

    def test_wrong_digest_never_promoted(self):
        self.open.return_value = Response(b"GGUF" + b"x" * (len(self.data)-4))
        with self.assertRaisesRegex(ModelDownloadError, "Контрольная сумма"):
            self.store.download(self.option, self.cancel)
        self.assertFalse(self.target.exists())

    def test_existing_file_never_overwritten(self):
        self.target.write_bytes(b"other")
        with self.assertRaises(ModelDownloadError):
            self.store.download(self.option, self.cancel)
        self.assertEqual(self.target.read_bytes(), b"other")
        self.open.assert_not_called()

    def test_insufficient_disk(self):
        self.store.free_bytes = lambda: 10
        with self.assertRaisesRegex(ModelDownloadError, "Недостаточно"):
            self.store.download(self.option, self.cancel)
        self.open.assert_not_called()

    def test_sharded_waits_for_all(self):
        second = ModelArtifact("second.gguf", len(self.data), self.artifact.sha256)
        option = ModelOption("fixture", "Fixture", "", "Qwen/fixture", "a" * 40, (self.artifact, second), 1)
        self.target.write_bytes(self.data)
        self.assertNotEqual(self.store.status(option).state, "installed")
        (self.target.parent / second.filename).write_bytes(self.data)
        self.assertEqual(self.store.local_path(option, verify=True).resolve(strict=True),
                         self.target.resolve(strict=True))


    def test_client_uses_only_local_model_argument(self):
        from castiel.llm.client import LlamaCppClient
        from castiel.config.settings import AppSettings
        import castiel.llm.client as module
        client = LlamaCppClient(AppSettings(), Mock())
        client._get_executable_and_model = Mock(return_value=(self.root / "llama-server.exe", self.option, self.target))
        process = Mock()
        process.poll.return_value = None
        response = Mock()
        response.__enter__ = Mock(return_value=Mock(status=200))
        response.__exit__ = Mock()
        with patch.object(module, "LOG_DIR", self.root), patch.object(module.subprocess, "Popen", return_value=process) as popen, patch.object(module, "urlopen", return_value=response):
            client._start_server()
            command = popen.call_args.args[0]
            self.assertEqual(command.count("--model"), 1)
            self.assertNotIn("--hf-repo", command)
            self.assertEqual(command[command.index("--model") + 1], str(self.target))
            client.shutdown()
