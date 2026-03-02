import os
import tempfile
import unittest
from unittest import mock

from src.notifications import (
    AppriseNotificationPlugin,
    FileSender,
    NotificationQueue,
    StdoutSender,
    build_notification_chunks,
    chunk_notification_lines,
    format_job_notification_lines,
    normalize_named_notifications,
)


class RecordingSender:
    def __init__(self):
        self.calls = []

    def send(self, urls, title, body):
        self.calls.append(
            {
                "urls": urls,
                "title": title,
                "body": body,
            }
        )


class TestNotificationFormatting(unittest.TestCase):
    def test_format_job_notification_lines(self):
        job_config = {"name": "job-one"}
        result = type(
            "Result",
            (),
            {"updated": True, "changed": 1, "skipped": 0, "message": "ok"},
        )
        lines = format_job_notification_lines(job_config, result, error=None)
        self.assertIn("job: job-one", lines)
        self.assertIn("status: ok", lines)
        self.assertIn("message: ok", lines)

    def test_free_space_skip_notification_contains_workspace_and_bytes(self):
        job_config = {
            "name": "workspace-a",
            "notification_scope": "workspace",
            "filesystem_path": "/var/cache/workspace-a",
            "free_bytes": 100,
            "required_bytes": 200,
            "min_free_bytes": 50,
        }
        result = type(
            "Result",
            (),
            {
                "updated": False,
                "changed": 0,
                "skipped": 1,
                "message": "workspace skipped: insufficient free space",
            },
        )

        lines = format_job_notification_lines(job_config, result, error=None)

        self.assertIn("workspace: workspace-a", lines)
        self.assertIn("filesystem: /var/cache/workspace-a", lines)
        self.assertIn("free: 100B", lines)
        self.assertIn("required: 200B", lines)
        self.assertIn("minimum: 50B", lines)

    def test_chunk_notification_lines(self):
        lines = [f"line-{index}" for index in range(6)]
        chunks = chunk_notification_lines(lines, max_lines=3, max_chars=100)
        self.assertEqual(len(chunks), 2)

    def test_build_notification_chunks_separators(self):
        entries = [["job: one", "status: ok"], ["job: two", "status: ok"]]
        chunks = build_notification_chunks(entries, max_lines=10, max_chars=200)
        self.assertEqual(len(chunks), 1)
        self.assertIn("-----", chunks[0])


class TestNotificationHandler(unittest.TestCase):
    def test_handler_groups_and_sends(self):
        sender = RecordingSender()
        queue = NotificationQueue()
        job_config = {
            "name": "job-one",
            "notifications": {
                "name": "work_pushover",
                "handler": "apprise",
                "enabled": True,
                "notify_on": ["success"],
                "urls": ["pover://user@token"],
                "max_chars": 50,
                "max_lines": 10,
                "rate_limit_seconds": 0,
            },
        }
        result = type(
            "Result",
            (),
            {"updated": True, "changed": 1, "skipped": 0, "message": "ok"},
        )
        queue.enqueue(job_config, result=result, error=None)
        plugin = AppriseNotificationPlugin(lambda config: sender)
        plugin.send(queue)
        self.assertGreaterEqual(len(sender.calls), 1)
        self.assertEqual(sender.calls[0]["urls"], ["pover://user@token"])
        self.assertIn("job: job-one", sender.calls[0]["body"])

    def test_notify_on_error_only(self):
        sender = RecordingSender()
        queue = NotificationQueue()
        job_config = {
            "name": "job-one",
            "notifications": {
                "name": "work_pushover",
                "handler": "apprise",
                "enabled": True,
                "notify_on": ["error"],
                "urls": ["pover://user@token"],
            },
        }
        queue.enqueue(job_config, result=None, error=RuntimeError("fail"))
        plugin = AppriseNotificationPlugin(lambda config: sender)
        plugin.send(queue)
        self.assertEqual(len(sender.calls), 1)

    def test_notify_on_recovered_only(self):
        sender = RecordingSender()
        queue = NotificationQueue()
        job_config = {
            "name": "job-one",
            "notifications": {
                "name": "work_pushover",
                "handler": "apprise",
                "enabled": True,
                "notify_on": ["recovered"],
                "urls": ["pover://user@token"],
            },
        }
        result = type(
            "Result",
            (),
            {"updated": True, "changed": 1, "skipped": 0, "message": "ok"},
        )
        queue.enqueue(job_config, result=result, error=None, transition=None)
        queue.enqueue(
            job_config,
            result=result,
            error=None,
            transition="failed_to_passing",
        )
        plugin = AppriseNotificationPlugin(lambda config: sender)
        plugin.send(queue)
        self.assertEqual(len(sender.calls), 1)
        self.assertIn("transition: failed_to_passing", sender.calls[0]["body"])

    def test_notify_on_must_be_list(self):
        with self.assertRaises(ValueError):
            normalize_named_notifications(
                [
                    {
                        "name": "work_pushover",
                        "handler": "apprise",
                        "notify_on": "success",
                        "urls": ["pover://user@token"],
                    }
                ]
            )


class TestNotificationOutputs(unittest.TestCase):
    def test_stdout_sender(self):
        sender = StdoutSender()
        with mock.patch("builtins.print") as mock_print:
            sender.send(urls=[], title="Title", body="Body")
        mock_print.assert_any_call("Title")
        mock_print.assert_any_call("Body")

    def test_file_sender(self):
        sender = None
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "notify.log")
            sender = FileSender(log_path)
            sender.send(urls=[], title="Title", body="Body")
            with open(log_path, "r", encoding="utf-8") as handle:
                content = handle.read()
        self.assertIn("Title", content)
        self.assertIn("Body", content)


if __name__ == "__main__":
    unittest.main()
