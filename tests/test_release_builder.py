import hashlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from io import BytesIO
import zipfile

from castiel.config.paths import PROJECT_ROOT

spec = importlib.util.spec_from_file_location("castiel_release_builder",PROJECT_ROOT/"packaging/build_windows.py")
builder = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = builder
spec.loader.exec_module(builder)


class FakeResponse(BytesIO):
    def geturl(self):
        return "https://example.test/asset.zip"


class ReleaseBuilderTest(unittest.TestCase):
    def test_hash_exact_size_and_no_network_if_supplied(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"supplied.bin"; path.write_bytes(b"abc")
            artifact=builder.Artifact("https://example.test/file",hashlib.sha256(b"abc").hexdigest(),3)
            with patch.object(builder,"urlopen",side_effect=AssertionError("network not expected")):
                self.assertEqual(builder.obtain(artifact,Path(temp)/"unused",path),path.resolve())
            path.write_bytes(b"abd")
            with self.assertRaisesRegex(ValueError,"SHA256"):
                builder.verify(path,artifact)
            path.write_bytes(b"abcd")
            with self.assertRaisesRegex(ValueError,"byte count"):
                builder.verify(path,artifact)

    def test_download_atomic_success_and_checksum_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"asset.bin"
            artifact=builder.Artifact("https://example.test/file",hashlib.sha256(b"right").hexdigest(),5)
            with patch.object(builder,"urlopen",return_value=FakeResponse(b"wrong")):
                with self.assertRaisesRegex(ValueError,"SHA256"):
                    builder.obtain(artifact,target)
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(temp).iterdir()),[])
            with patch.object(builder,"urlopen",return_value=FakeResponse(b"right")):
                builder.obtain(artifact,target)
            self.assertEqual(target.read_bytes(),b"right")

    def test_offline_error_does_not_leave_partial(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"asset.bin"
            artifact=builder.Artifact("https://example.test/file",hashlib.sha256(b"x").hexdigest(),1)
            with patch.object(builder,"urlopen",side_effect=OSError("offline")):
                with self.assertRaises(OSError):
                    builder.obtain(artifact,target)
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(temp).iterdir()),[])

    def test_extract_rejects_traversal_and_accepts_normal(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); archive=base/"asset.zip"
            with zipfile.ZipFile(archive,"w") as out:
                out.writestr("../escaped.txt","bad")
            with self.assertRaises(ValueError):
                builder.safe_extract(archive,base/"out")
            self.assertFalse((base/"escaped.txt").exists())
            with zipfile.ZipFile(archive,"w") as out:
                out.writestr("safe/file.txt","ok")
            builder.safe_extract(archive,base/"out")
            self.assertEqual((base/"out/safe/file.txt").read_text(),"ok")

    def test_install_script_preserves_profile(self):
        text=(PROJECT_ROOT/"packaging/CASTIEL.nsi").read_text(encoding="utf-8")
        self.assertIn("RequestExecutionLevel user",text)
        self.assertIn("CRCCheck force",text)
        self.assertIn("IfFileExists",text)
        uninstall=text.split('Section "Uninstall"',1)[1]
        self.assertNotIn("$LOCALAPPDATA\\CASTIEL",uninstall)
        self.assertIn('RMDir /r "$INSTDIR\\app"',uninstall)
        self.assertIn('CreateShortcut "$DESKTOP\\CASTIEL.lnk"',text)
