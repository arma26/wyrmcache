import importlib.util
import os
import tempfile
import textwrap
import unittest
from pathlib import Path


def _load_release_metadata_module():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "generate_release_metadata.py"
    if not script_path.exists():
        raise unittest.SkipTest("release metadata script is not available in wheel-test environments")
    spec = importlib.util.spec_from_file_location("generate_release_metadata", script_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestReleaseMetadata(unittest.TestCase):
    def test_build_release_notes_uses_previous_semver_tag_range(self):
        module = _load_release_metadata_module()
        notes = module.build_release_notes(
            "v0.4.0",
            [
                "v0.1.0",
                "v0.3.2",
                "v0.4.0",
            ],
            [
                ("a438b130", "test: define job-aware import behavior"),
                ("c17b0391", "refactor: add core import execution path"),
                ("dc07cdaf", "feat: add file_repo_latest local import planning"),
            ],
        )
        self.assertIn("# wyrmcache v0.4.0", notes)
        self.assertIn("Changes since v0.3.2.", notes)
        self.assertIn("- a438b130 test: define job-aware import behavior", notes)
        self.assertNotIn("v0.1.0", notes)

    def test_main_writes_release_title_and_body_files(self):
        module = _load_release_metadata_module()
        with tempfile.TemporaryDirectory() as tmp:
            body_path = os.path.join(tmp, "release-notes.md")
            title_path = os.path.join(tmp, "release-title.txt")
            exit_code = module.main(
                [
                    "--tag",
                    "v0.4.0",
                    "--title-path",
                    title_path,
                    "--body-path",
                    body_path,
                    "--previous-tag",
                    "v0.3.2",
                    "--git-log",
                    textwrap.dedent(
                        """\
                        a548e5ee\tfeat: support post-import source deletion
                        de9e0193\tux: make validate-downloads verbose by default
                        """
                    ),
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertEqual(Path(title_path).read_text(encoding="utf-8"), "wyrmcache v0.4.0\n")
            body = Path(body_path).read_text(encoding="utf-8")
            self.assertIn("Changes since v0.3.2.", body)
            self.assertIn("- a548e5ee feat: support post-import source deletion", body)


if __name__ == "__main__":
    unittest.main()
