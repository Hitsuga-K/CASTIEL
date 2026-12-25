from pathlib import Path
import tempfile
import os
import unittest
from unittest.mock import patch

from castiel.config import paths
from castiel.config import settings


class ReleaseLayoutTest(unittest.TestCase):
    def test_installed_resources_and_data_are_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            resource, workspace = paths.packaged_roots(base/"Program Files"/"_internal", base/"profile")
            self.assertEqual(resource, (base/"Program Files"/"_internal").resolve())
            self.assertEqual(workspace, (base/"profile"/"CASTIEL").resolve())
            self.assertNotIn(resource, workspace.parents)

    def test_packaged_server_is_fixed_not_user_redirectable(self):
        with tempfile.TemporaryDirectory(dir=paths.PROJECT_ROOT) as temp:
            store = settings.SettingsStore(Path(temp)/"settings.json")
            store.update(server_path="malicious.exe")
            with patch.object(settings,"PACKAGED",True):
                self.assertEqual(store.resolve_server_path(),settings.LLAMA_SERVER_FILE)
            with patch.object(settings,"PACKAGED",False):
                self.assertEqual(store.resolve_server_path(),paths.PROJECT_ROOT/"malicious.exe")

    def test_development_roots_unchanged(self):
        self.assertFalse(paths.PACKAGED)
        self.assertEqual(paths.RESOURCE_ROOT,paths.PROJECT_ROOT)
        self.assertTrue(paths.PERSONALITY_FILE.is_file())
        self.assertTrue(paths.is_within_project(paths.MODEL_FILE))

    def test_external_environment_removes_only_bundle_paths(self):
        from castiel.config.external import sanitized_environment
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp)/"bundle"
            other = Path(temp)/"other"
            env = {"PATH": os.pathsep.join((str(other),str(bundle/"Qt/bin"))),
                   "QT_PLUGIN_PATH": str(bundle/"plugins"),"TOKEN":"unchanged"}
            result = sanitized_environment(env,bundle)
            self.assertEqual(result["PATH"],str(other))
            self.assertNotIn("QT_PLUGIN_PATH",result)
            self.assertEqual(result["TOKEN"],"unchanged")
