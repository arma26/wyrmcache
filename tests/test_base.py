import unittest


class LoggedTestCase(unittest.TestCase):
    def tearDown(self) -> None:
        outcome = getattr(self, "_outcome", None)
        status = "ok"
        if outcome:
            errors = getattr(outcome, "errors", None)
            failures = getattr(outcome, "failures", None)
            if errors is None or failures is None:
                result = getattr(outcome, "result", None)
                errors = getattr(result, "errors", None)
                failures = getattr(result, "failures", None)
            if errors is not None and failures is not None:
                for test, exc in errors + failures:
                    if test is self and exc is not None:
                        status = "fail"
                        break
            else:
                success = getattr(outcome, "success", None)
                if success is False:
                    status = "fail"
        print(f"status={status} test={self.id()}")
