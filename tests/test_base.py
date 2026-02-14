import unittest


class LoggedTestCase(unittest.TestCase):
    def tearDown(self) -> None:
        outcome = getattr(self, "_outcome", None)
        status = "ok"
        if outcome:
            result = getattr(outcome, "result", None)
            if result:
                for test, exc in result.errors + result.failures:
                    if test is self and exc is not None:
                        status = "fail"
                        break
        print(f"status={status} test={self.id()}")
