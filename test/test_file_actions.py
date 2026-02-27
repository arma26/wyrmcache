import os
import stat
import tempfile

from src.core import PluginRegistry, StateStore, run_typed_job
from test.test_base import LoggedTestCase


class TestFileActions(LoggedTestCase):
    def test_file_copy_runs_as_stateless_core_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            registry = PluginRegistry()
            result = run_typed_job(
                registry,
                {
                    "name": "copy-docs",
                    "type": "copy",
                    "source_dir": source,
                    "dest_dir": ".",
                },
                state,
                downloads,
            )

            self.assertTrue(result.updated)
            copied_path = os.path.join(downloads, "copy-docs", "guide.md")
            self.assertTrue(os.path.exists(copied_path))
            self.assertEqual(state.get_plugin_state("copy"), {})
            manifests = [
                name for name in os.listdir(os.path.dirname(copied_path))
                if name.startswith("manifest-") and name.endswith(".json")
            ]
            self.assertEqual(manifests, [])

    def test_file_copy_allows_absolute_destination_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            dropbox = os.path.join(tmp, "Dropbox")
            os.makedirs(source, exist_ok=True)
            os.makedirs(dropbox, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            result = run_typed_job(
                PluginRegistry(),
                {
                    "name": "copy-docs",
                    "type": "copy",
                    "source_dir": source,
                    "dest_dir": dropbox,
                    "overwrite_destination": True,
                    "protect_destination": False,
                },
                state,
                os.path.join(tmp, "downloads"),
            )

            self.assertTrue(result.updated)
            self.assertTrue(os.path.exists(os.path.join(dropbox, "guide.md")))

    def test_file_copy_can_create_relative_destination_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            result = run_typed_job(
                PluginRegistry(),
                {
                    "name": "copy-docs",
                    "type": "copy",
                    "source_dir": source,
                    "dest_dir": "dropbox",
                    "create_dest_dir": True,
                },
                state,
                downloads,
            )

            self.assertTrue(result.updated)
            self.assertTrue(
                os.path.exists(os.path.join(downloads, "copy-docs", "dropbox", "guide.md"))
            )

    def test_file_copy_create_dest_dir_rejects_missing_absolute_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            absolute_dest = os.path.join(tmp, "missing-parent", "dropbox")
            os.makedirs(source, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            with self.assertRaises(ValueError) as ctx:
                run_typed_job(
                    PluginRegistry(),
                    {
                        "name": "copy-docs",
                        "type": "copy",
                        "source_dir": source,
                        "dest_dir": absolute_dest,
                        "create_dest_dir": True,
                    },
                    state,
                    os.path.join(tmp, "downloads"),
                )

            self.assertIn("destination root parent must exist", str(ctx.exception))

    def test_file_copy_applies_file_mode_to_destination_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            result = run_typed_job(
                PluginRegistry(),
                {
                    "name": "copy-docs",
                    "type": "copy",
                    "source_dir": source,
                    "dest_dir": ".",
                    "file_mode": "0640",
                },
                state,
                downloads,
            )

            self.assertTrue(result.updated)
            dest_path = os.path.join(downloads, "copy-docs", "guide.md")
            self.assertEqual(stat.S_IMODE(os.stat(dest_path).st_mode), 0o640)

    def test_file_copy_applies_dir_mode_to_created_destination_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            result = run_typed_job(
                PluginRegistry(),
                {
                    "name": "copy-docs",
                    "type": "copy",
                    "source_dir": source,
                    "dest_dir": "dropbox",
                    "create_dest_dir": True,
                    "dir_mode": "0750",
                },
                state,
                downloads,
            )

            self.assertTrue(result.updated)
            dest_root = os.path.join(downloads, "copy-docs", "dropbox")
            self.assertEqual(stat.S_IMODE(os.stat(dest_root).st_mode), 0o750)
