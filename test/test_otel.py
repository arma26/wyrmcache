import os
import subprocess
import sys
import types
from unittest import mock

from src import otel
from test.test_base import LoggedTestCase


class TestOtel(LoggedTestCase):
    def setUp(self) -> None:
        otel._INITIALIZED = False
        otel._TRACER = None

    def tearDown(self) -> None:
        otel._INITIALIZED = False
        otel._TRACER = None
        super().tearDown()

    def test_normalize_otel_defaults(self):
        data = otel.normalize_otel_config(None)
        self.assertFalse(data["enabled"])
        self.assertTrue(data["instrument_logging"])
        self.assertIsNone(data["service_name"])

    def test_normalize_otel_rejects_invalid_enabled(self):
        with self.assertRaises(ValueError):
            otel.normalize_otel_config({"enabled": "maybe"})

    def test_init_otel_disabled_returns_none(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            tracer = otel.init_otel({"enabled": False})
        self.assertIsNone(tracer)

    def test_init_otel_enabled_missing_core_deps_warns(self):
        real_import_module = otel.importlib.import_module

        def fake_import_module(name: str):
            if name.startswith("opentelemetry"):
                raise ImportError("missing")
            return real_import_module(name)

        with mock.patch("src.otel.importlib.import_module", side_effect=fake_import_module):
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch("builtins.print") as mock_print:
                    tracer = otel.init_otel({"enabled": True, "service_name": "svc"})
                self.assertIsNone(tracer)
                self.assertEqual(os.environ["OTEL_SERVICE_NAME"], "svc")
                self.assertEqual(
                    os.environ["OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED"],
                    "true",
                )
                self.assertTrue(
                    any("optional dependencies are missing" in str(call) for call in mock_print.call_args_list)
                )

    def test_init_otel_missing_logging_dep_keeps_tracing(self):
        configure_called = {"value": False}
        real_import_module = otel.importlib.import_module

        fake_trace = types.ModuleType("opentelemetry.trace")
        fake_trace.get_tracer = lambda name: f"tracer:{name}"  # noqa: E731

        fake_distro = types.ModuleType("opentelemetry.distro")

        def configure_opentelemetry() -> None:
            configure_called["value"] = True

        fake_distro.configure_opentelemetry = configure_opentelemetry

        def fake_import_module(name: str):
            if name == "opentelemetry.trace":
                return fake_trace
            if name == "opentelemetry.distro":
                return fake_distro
            if name == "opentelemetry.instrumentation.logging":
                raise ImportError("missing logging")
            return real_import_module(name)

        with mock.patch("builtins.print") as mock_print:
            with mock.patch("src.otel.importlib.import_module", side_effect=fake_import_module):
                tracer = otel.init_otel({"enabled": True, "instrument_logging": True})

        self.assertEqual(tracer, "tracer:wyrmcache.app")
        self.assertTrue(configure_called["value"])
        self.assertTrue(any("Continuing without log instrumentation." in str(call) for call in mock_print.call_args_list))

    def test_init_otel_enabled_uses_mocked_modules(self):
        configure_called = {"value": False}
        logging_called = {"value": False}

        fake_trace = types.ModuleType("opentelemetry.trace")
        fake_trace.get_tracer = lambda name: f"tracer:{name}"  # noqa: E731

        fake_opentelemetry = types.ModuleType("opentelemetry")
        fake_opentelemetry.trace = fake_trace

        fake_distro = types.ModuleType("opentelemetry.distro")

        def configure_opentelemetry() -> None:
            configure_called["value"] = True

        fake_distro.configure_opentelemetry = configure_opentelemetry

        fake_instr_pkg = types.ModuleType("opentelemetry.instrumentation")
        fake_instr_logging = types.ModuleType("opentelemetry.instrumentation.logging")

        class LoggingInstrumentor:
            def instrument(self, set_logging_format: bool = False) -> None:
                if set_logging_format is False:
                    logging_called["value"] = True

        fake_instr_logging.LoggingInstrumentor = LoggingInstrumentor

        fake_modules = {
            "opentelemetry": fake_opentelemetry,
            "opentelemetry.trace": fake_trace,
            "opentelemetry.distro": fake_distro,
            "opentelemetry.instrumentation": fake_instr_pkg,
            "opentelemetry.instrumentation.logging": fake_instr_logging,
        }

        with mock.patch.dict(sys.modules, fake_modules):
            with mock.patch.dict(os.environ, {}, clear=True):
                tracer = otel.init_otel({"enabled": True, "instrument_logging": True})

        self.assertEqual(tracer, "tracer:wyrmcache.app")
        self.assertTrue(configure_called["value"])
        self.assertTrue(logging_called["value"])

    def test_mark_span_error_records_exception(self):
        class FakeSpan:
            def __init__(self) -> None:
                self.error = None
                self.status = None

            def record_exception(self, exc: Exception) -> None:
                self.error = exc

            def set_status(self, status: object) -> None:
                self.status = status

        fake_status_mod = types.ModuleType("opentelemetry.trace.status")

        class StatusCode:
            ERROR = "ERROR"

        class Status:
            def __init__(self, code: str, description: str):
                self.code = code
                self.description = description

        fake_status_mod.Status = Status
        fake_status_mod.StatusCode = StatusCode

        with mock.patch.dict(sys.modules, {"opentelemetry.trace.status": fake_status_mod}):
            span = FakeSpan()
            err = RuntimeError("boom")
            otel.mark_span_error(span, err)

        self.assertEqual(span.error, err)
        self.assertEqual(span.status.code, "ERROR")
        self.assertEqual(span.status.description, "boom")

    def test_init_otel_warns_on_otlp_without_endpoint(self):
        configure_called = {"value": False}
        real_import_module = otel.importlib.import_module

        fake_trace = types.ModuleType("opentelemetry.trace")
        fake_trace.get_tracer = lambda name: f"tracer:{name}"  # noqa: E731

        fake_distro = types.ModuleType("opentelemetry.distro")

        def configure_opentelemetry() -> None:
            configure_called["value"] = True

        fake_distro.configure_opentelemetry = configure_opentelemetry

        def fake_import_module(name: str):
            if name == "opentelemetry.trace":
                return fake_trace
            if name == "opentelemetry.distro":
                return fake_distro
            if name == "opentelemetry.instrumentation.logging":
                raise ImportError("missing logging")
            return real_import_module(name)

        with mock.patch("builtins.print") as mock_print:
            with mock.patch("src.otel.importlib.import_module", side_effect=fake_import_module):
                with mock.patch.dict(
                    os.environ,
                    {"OTEL_TRACES_EXPORTER": "otlp"},
                    clear=True,
                ):
                    tracer = otel.init_otel({"enabled": True, "instrument_logging": False})
        self.assertEqual(tracer, "tracer:wyrmcache.app")
        self.assertTrue(configure_called["value"])
        self.assertTrue(
            any(
                "OTEL_EXPORTER_OTLP_ENDPOINT is missing" in str(call)
                for call in mock_print.call_args_list
            )
        )

    def test_init_otel_installs_sdk_provider_for_plain_process_runs(self):
        env = os.environ.copy()
        env.update(
            {
                "OTEL_TRACES_EXPORTER": "console",
                "OTEL_LOGS_EXPORTER": "none",
                "OTEL_METRICS_EXPORTER": "none",
            }
        )
        script = """
from opentelemetry import trace
from src import otel

tracer = otel.init_otel(
    {
        "enabled": True,
        "service_name": "wyrmcache-test",
        "instrument_logging": False,
    }
)
provider = trace.get_tracer_provider()
print(type(provider).__name__)
print(type(tracer).__name__ if tracer is not None else "None")
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        self.assertGreaterEqual(len(lines), 2)
        self.assertNotEqual(lines[0], "ProxyTracerProvider")
        self.assertNotEqual(lines[1], "ProxyTracer")

    def test_run_span_ids_formats_trace_and_span(self):
        class FakeSpanContext:
            trace_id = int("1234", 16)
            span_id = int("abcd", 16)

        class FakeSpan:
            def get_span_context(self):
                return FakeSpanContext()

        span_ids = otel.run_span_ids(FakeSpan())
        self.assertEqual(
            span_ids,
            (
                "00000000000000000000000000001234",
                "000000000000abcd",
            ),
        )
