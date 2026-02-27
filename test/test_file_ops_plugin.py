import os
import shutil
import tempfile
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.file_ops_plugin import FileCopyPlugin, FileMovePlugin
from test.test_base import LoggedTestCase


class TestFileCopyPlugin(LoggedTestCase):
    def test_copy_records_preflight_and_transfer_timings(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            output_dir = os.path.join(tmp, "workspace")
            os.makedirs(source, exist_ok=True)
            os.makedirs(output_dir, exist_ok=True)
            src_file = os.path.join(source, "file.txt")
            with open(src_file, "w", encoding="utf-8") as handle:
                handle.write("payload")

            listing = plugin.list_resources(
                {
                    "type": "copy",
                    "name": "copy-docs",
                    "source_dir": source,
                    "output_dir": output_dir,
                },
                {"versions": {}},
            )
            self.assertEqual(len(listing.resources), 1)
            resource = listing.resources[0]
            self.assertIn("preflight", resource.meta.get("otel_timings", {}))

            temp_path = os.path.join(tmp, "tmpfile")
            plugin.fetch(resource, temp_path)
            self.assertIn("transfer", resource.meta.get("otel_timings", {}))

    def test_copy_include_exclude_filters(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(os.path.join(source, "docs", "private"), exist_ok=True)
            os.makedirs(os.path.join(source, "docs", "sub"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs", "dropbox", "docs"), exist_ok=True)
            with open(os.path.join(source, "docs", "a.md"), "w", encoding="utf-8") as handle:
                handle.write("a")
            with open(os.path.join(source, "docs", "sub", "c.md"), "w", encoding="utf-8") as handle:
                handle.write("c")
            with open(os.path.join(source, "docs", "private", "b.md"), "w", encoding="utf-8") as handle:
                handle.write("b")
            with open(os.path.join(source, "notes.txt"), "w", encoding="utf-8") as handle:
                handle.write("n")

            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "include": ["docs/**/*.md"],
                "exclude": ["docs/private/*"],
                "dest_dir": "dropbox/docs",
                "disable_versioning": True,
            }
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            result = run_job(plugin, job, state, downloads)

            self.assertTrue(result.updated)
            self.assertEqual(result.changed, 2)
            self.assertTrue(
                os.path.exists(
                    os.path.join(downloads, "copy-docs", "dropbox", "docs", "docs", "a.md")
                )
            )
            self.assertTrue(
                os.path.exists(
                    os.path.join(
                        downloads, "copy-docs", "dropbox", "docs", "docs", "sub", "c.md"
                    )
                )
            )
            self.assertFalse(
                os.path.exists(
                    os.path.join(
                        downloads, "copy-docs", "dropbox", "docs", "docs", "private", "b.md"
                    )
                )
            )
            self.assertTrue(os.path.exists(os.path.join(source, "docs", "a.md")))

    def test_copy_missing_source_dir_fails_preflight(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            downloads = os.path.join(tmp, "downloads")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": os.path.join(tmp, "missing"),
                "disable_versioning": True,
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("source_dir does not exist", str(ctx.exception))

    def test_copy_relative_source_dir_is_resolved_from_output_dir(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = os.path.join(tmp, "workspace")
            os.makedirs(os.path.join(output_dir, "repo", "docs"), exist_ok=True)
            os.makedirs(os.path.join(output_dir, "dropbox", "docs"), exist_ok=True)
            with open(
                os.path.join(output_dir, "repo", "docs", "guide.md"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write("guide")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": "repo/docs",
                "output_dir": output_dir,
                "disable_versioning": True,
                "dest_dir": "dropbox/docs",
            }
            result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertTrue(result.updated)
            self.assertTrue(
                os.path.exists(
                    os.path.join(output_dir, "dropbox", "docs", "guide.md")
                )
            )

    def test_copy_allows_absolute_dest_dir(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            dropbox = os.path.join(tmp, "Dropbox")
            os.makedirs(source, exist_ok=True)
            os.makedirs(dropbox, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "dest_dir": dropbox,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertTrue(os.path.exists(os.path.join(dropbox, "guide.md")))

    def test_copy_requires_destination_root_to_exist(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            missing_dest = os.path.join(tmp, "missing-dropbox")
            os.makedirs(source, exist_ok=True)
            with open(os.path.join(source, "guide.md"), "w", encoding="utf-8") as handle:
                handle.write("guide")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "dest_dir": missing_dest,
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("destination root must exist", str(ctx.exception))

    def test_copy_protect_destination_fails_preflight(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("source")
            with open(
                os.path.join(downloads, "copy-docs", "file.txt"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write("dest")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "protect_destination": True,
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("destination exists and is protected", str(ctx.exception))

    def test_copy_preflight_fails_when_destination_is_not_writable(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "move-docs"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("source")

            real_access = os.access
            blocked_parent = os.path.join(downloads, "copy-docs")

            def fake_access(path, mode):
                if os.path.abspath(path) == os.path.abspath(blocked_parent) and mode & (
                    os.W_OK | os.X_OK
                ):
                    return False
                return real_access(path, mode)

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
            }
            with mock.patch("src.plugins.file_ops_plugin.os.access", side_effect=fake_access):
                with self.assertRaises(RuntimeError) as ctx:
                    run_job(plugin, job, state, downloads)
            self.assertIn("not writable/executable", str(ctx.exception))

    def test_copy_uses_rsync_when_available(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
            }
            seen = []

            def fake_run(cmd, check, capture_output, text, **kwargs):
                _ = check, capture_output, text
                if cmd[:2] == ["rsync", "--version"]:
                    return mock.Mock(returncode=0, stdout="rsync version 3.2.7\n", stderr="")
                seen.append(cmd[0])
                shutil.copy2(cmd[-2], cmd[-1])
                return mock.Mock(returncode=0, stdout="", stderr="")

            def fake_which(name):
                if name == "rsync":
                    return "/usr/bin/rsync"
                return None

            with mock.patch("src.plugins.file_ops_plugin.shutil.which", side_effect=fake_which):
                with mock.patch("subprocess.run", side_effect=fake_run):
                    result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertIn("rsync", seen)

    def test_copy_openrsync_falls_back_when_gnu_flags_are_rejected(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "metadata_policy": "minimal",
            }

            def fake_run(cmd, check, capture_output, text, **kwargs):
                _ = check, capture_output, text, kwargs
                if cmd[:2] == ["rsync", "--version"]:
                    return mock.Mock(returncode=0, stdout="openrsync: protocol version 29\n", stderr="")
                if cmd[0] == "rsync":
                    shutil.copy2(cmd[-2], cmd[-1])
                    return mock.Mock(returncode=0, stdout="", stderr="")
                raise AssertionError(cmd)

            with mock.patch("src.plugins.file_ops_plugin.shutil.which", return_value="/usr/bin/rsync"):
                with mock.patch("subprocess.run", side_effect=fake_run):
                    result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertTrue(
                os.path.exists(os.path.join(downloads, "copy-docs", "file.txt"))
            )

    def test_copy_passes_rsync_args(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "rsync_args": ["--inplace", "--checksum"],
            }
            seen_cmds = []

            def fake_run(cmd, check, capture_output, text, **kwargs):
                _ = check, capture_output, text
                if cmd[:2] == ["rsync", "--version"]:
                    return mock.Mock(returncode=0, stdout="rsync version 3.2.7\n", stderr="")
                seen_cmds.append(cmd)
                shutil.copy2(cmd[-2], cmd[-1])
                return mock.Mock(returncode=0, stdout="", stderr="")

            def fake_which(name):
                if name == "rsync":
                    return "/usr/bin/rsync"
                return None

            with mock.patch("src.plugins.file_ops_plugin.shutil.which", side_effect=fake_which):
                with mock.patch("subprocess.run", side_effect=fake_run):
                    result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            cmd = seen_cmds[-1]
            self.assertIn("--inplace", cmd)
            self.assertIn("--checksum", cmd)

    def test_copy_rejects_invalid_rsync_args(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "move-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "rsync_args": {"bad": "type"},
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("rsync_args must be a string or list", str(ctx.exception))

    def test_copy_rejects_hardlink_transfer_mode(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "transfer_mode": "hardlink",
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("only supported for move", str(ctx.exception))

    def test_copy_dry_run_does_not_write(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "dry_run": True,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertFalse(result.updated)
            self.assertIn("dry-run", result.message)
            self.assertIn("would_create=1", result.message)
            self.assertFalse(os.path.exists(os.path.join(downloads, "copy-docs", "file.txt")))

    def test_copy_mirror_mode_requires_delete_guard(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "keep.txt"), "w", encoding="utf-8") as handle:
                handle.write("keep")
            with open(os.path.join(downloads, "copy-docs", "stale.txt"), "w", encoding="utf-8") as handle:
                handle.write("stale")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "sync_mode": "mirror",
                "disable_versioning": True,
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("mirror_delete=true", str(ctx.exception))

    def test_copy_mirror_mode_max_deletes_guard(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "keep.txt"), "w", encoding="utf-8") as handle:
                handle.write("keep")
            for name in ("a.txt", "b.txt"):
                with open(os.path.join(downloads, "copy-docs", name), "w", encoding="utf-8") as handle:
                    handle.write("stale")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "sync_mode": "mirror",
                "mirror_delete": True,
                "max_deletes": 1,
                "disable_versioning": True,
            }
            with self.assertRaises(RuntimeError) as ctx:
                run_job(plugin, job, state, downloads)
            self.assertIn("exceed max_deletes", str(ctx.exception))

    def test_copy_mirror_mode_deletes_stale_files(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "keep.txt"), "w", encoding="utf-8") as handle:
                handle.write("keep")
            stale = os.path.join(downloads, "copy-docs", "stale.txt")
            with open(stale, "w", encoding="utf-8") as handle:
                handle.write("stale")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "sync_mode": "mirror",
                "mirror_delete": True,
                "disable_versioning": True,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertFalse(os.path.exists(stale))

    def test_copy_overwrite_destination_replaces_existing(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("new")
            dest_path = os.path.join(downloads, "copy-docs", "file.txt")
            with open(dest_path, "w", encoding="utf-8") as handle:
                handle.write("old")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "overwrite_destination": True,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            with open(dest_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "new")

    def test_copy_allow_symlinks(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            target = os.path.join(source, "target.txt")
            link = os.path.join(source, "link.txt")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("payload")
            os.symlink(target, link)
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()

            job_block = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "include": ["link.txt"],
                "disable_versioning": True,
            }
            result_block = run_job(plugin, job_block, state, downloads)
            self.assertFalse(result_block.updated)

            job_allow = dict(job_block)
            job_allow["allow_symlinks"] = True
            result_allow = run_job(plugin, job_allow, state, downloads)
            self.assertTrue(result_allow.updated)
            with open(
                os.path.join(downloads, "copy-docs", "link.txt"),
                "r",
                encoding="utf-8",
            ) as handle:
                self.assertEqual(handle.read(), "payload")

    def test_copy_link_policy_follow(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            target = os.path.join(source, "target.txt")
            link = os.path.join(source, "link.txt")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("payload")
            os.symlink(target, link)
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "include": ["link.txt"],
                "disable_versioning": True,
                "link_policy": "follow",
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)

    def test_copy_falls_back_to_cp(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
            }
            seen = []

            def fake_run(cmd, check, capture_output, text, **kwargs):
                _ = check, capture_output, text
                seen.append(cmd[0])
                shutil.copy2(cmd[-2], cmd[-1])
                return mock.Mock(returncode=0, stdout="", stderr="")

            def fake_which(name):
                if name == "cp":
                    return "/bin/cp"
                return None

            with mock.patch("src.plugins.file_ops_plugin.shutil.which", side_effect=fake_which):
                with mock.patch("subprocess.run", side_effect=fake_run):
                    result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertIn("cp", seen)

    def test_copy_metadata_policy_minimal_uses_cp_without_p(self):
        plugin = FileCopyPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            with open(os.path.join(source, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "copy-docs",
                "type": "copy",
                "source_dir": source,
                "disable_versioning": True,
                "metadata_policy": "minimal",
            }
            seen_cmds = []

            def fake_run(cmd, check, capture_output, text, **kwargs):
                _ = check, capture_output, text
                seen_cmds.append(cmd)
                shutil.copy2(cmd[-2], cmd[-1])
                return mock.Mock(returncode=0, stdout="", stderr="")

            def fake_which(name):
                if name == "cp":
                    return "/bin/cp"
                return None

            with mock.patch("src.plugins.file_ops_plugin.shutil.which", side_effect=fake_which):
                with mock.patch("subprocess.run", side_effect=fake_run):
                    result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertEqual(seen_cmds[0][0], "cp")
            self.assertNotIn("-p", seen_cmds[0])


class TestFileMovePlugin(LoggedTestCase):
    def test_move_removes_source_after_success(self):
        plugin = FileMovePlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "move-docs"), exist_ok=True)
            source_file = os.path.join(source, "file.txt")
            with open(source_file, "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "move-docs",
                "type": "move",
                "source_dir": source,
                "disable_versioning": True,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertFalse(os.path.exists(source_file))
            self.assertTrue(
                os.path.exists(os.path.join(downloads, "move-docs", "file.txt"))
            )

    def test_move_allows_absolute_dest_dir(self):
        plugin = FileMovePlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            dropbox = os.path.join(tmp, "Dropbox")
            os.makedirs(source, exist_ok=True)
            os.makedirs(dropbox, exist_ok=True)
            source_file = os.path.join(source, "file.txt")
            with open(source_file, "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "move-docs",
                "type": "move",
                "source_dir": source,
                "disable_versioning": True,
                "dest_dir": dropbox,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertFalse(os.path.exists(source_file))
            self.assertTrue(os.path.exists(os.path.join(dropbox, "file.txt")))

    def test_move_keeps_source_when_preflight_fails(self):
        plugin = FileMovePlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "copy-docs"), exist_ok=True)
            os.makedirs(os.path.join(downloads, "move-docs"), exist_ok=True)
            source_file = os.path.join(source, "file.txt")
            with open(source_file, "w", encoding="utf-8") as handle:
                handle.write("payload")
            with open(
                os.path.join(downloads, "move-docs", "file.txt"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write("existing")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "move-docs",
                "type": "move",
                "source_dir": source,
                "disable_versioning": True,
                "protect_destination": True,
            }
            with self.assertRaises(RuntimeError):
                run_job(plugin, job, state, downloads)
            self.assertTrue(os.path.exists(source_file))

    def test_move_dry_run_keeps_source(self):
        plugin = FileMovePlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "move-docs"), exist_ok=True)
            source_file = os.path.join(source, "file.txt")
            with open(source_file, "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "move-docs",
                "type": "move",
                "source_dir": source,
                "disable_versioning": True,
                "dry_run": True,
            }
            result = run_job(plugin, job, state, downloads)
            self.assertFalse(result.updated)
            self.assertIn("dry-run", result.message)
            self.assertTrue(os.path.exists(source_file))
            self.assertFalse(
                os.path.exists(os.path.join(downloads, "move-docs", "file.txt"))
            )

    def test_move_supports_hardlink_transfer_mode(self):
        plugin = FileMovePlugin()
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source")
            downloads = os.path.join(tmp, "downloads")
            os.makedirs(source, exist_ok=True)
            os.makedirs(os.path.join(downloads, "move-docs"), exist_ok=True)
            source_file = os.path.join(source, "file.txt")
            with open(source_file, "w", encoding="utf-8") as handle:
                handle.write("payload")
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job = {
                "name": "move-docs",
                "type": "move",
                "source_dir": source,
                "disable_versioning": True,
                "transfer_mode": "hardlink",
            }
            result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertFalse(os.path.exists(source_file))
