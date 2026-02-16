import os
import unittest

from src.notifications import AppriseSender


class TestNotificationsLive(unittest.TestCase):
    def test_pushover_notification(self):
        if os.getenv("RUN_LIVE_NOTIFICATIONS") != "1":
            self.skipTest("Set RUN_LIVE_NOTIFICATIONS=1 to enable live tests")
        token = os.getenv("PUSHOVER_TOKEN")
        user = os.getenv("PUSHOVER_USER")
        device = os.getenv("PUSHOVER_DEVICE")
        if not token or not user:
            self.skipTest("PUSHOVER_TOKEN and PUSHOVER_USER are required for live tests")
        url = f"pover://{user}@{token}"
        if device:
            url = f"{url}?device={device}"
        sender = AppriseSender()
        sender.send(
            urls=[url],
            title="Wyrmcache dev test",
            chunks=["live notification test"],
            rate_limit_seconds=0,
        )


if __name__ == "__main__":
    unittest.main()
