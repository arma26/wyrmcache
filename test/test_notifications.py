import unittest

from src.notifications import (
    AppriseNotificationPlugin,
    NotificationQueue,
    build_notification_chunks,
    chunk_notification_lines,
    format_job_notification_lines,
)


class RecordingSender:
    def __init__(self):
        self.calls = []

    def send(self, urls, title, chunks, rate_limit_seconds):
        self.calls.append(
            {
                "urls": urls,
                "title": title,
                "chunks": chunks,
                "rate_limit_seconds": rate_limit_seconds,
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
                "enabled": True,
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
        plugin = AppriseNotificationPlugin(sender)
        plugin.send(queue)
        self.assertEqual(len(sender.calls), 1)
        self.assertEqual(sender.calls[0]["urls"], ["pover://user@token"])
        self.assertIn("job: job-one", sender.calls[0]["chunks"][0])


if __name__ == "__main__":
    unittest.main()
