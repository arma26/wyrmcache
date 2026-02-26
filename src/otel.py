from __future__ import annotations

import os
import sys
import importlib
from contextlib import nullcontext
from typing import Any, ContextManager, Dict


_TRACER: Any | None = None
_INITIALIZED = False


def normalize_otel_config(value: Any) -> Dict[str, Any]:
    if value is None:
        return {
            "enabled": False,
            "service_name": None,
            "instrument_logging": True,
        }
    if not isinstance(value, dict):
        raise ValueError("Config otel must be a mapping when provided")
    config = {
        "enabled": _coerce_bool(value.get("enabled", False), "otel.enabled"),
        "service_name": value.get("service_name"),
        "instrument_logging": _coerce_bool(
            value.get("instrument_logging", True),
            "otel.instrument_logging",
        ),
    }
    service_name = config["service_name"]
    if service_name is not None and not isinstance(service_name, str):
        raise ValueError("Config otel.service_name must be a string when provided")
    return config


def init_otel(config: Dict[str, Any]) -> Any | None:
    global _INITIALIZED
    global _TRACER
    if _INITIALIZED:
        return _TRACER
    _INITIALIZED = True

    if not config.get("enabled"):
        return None

    service_name = config.get("service_name")
    if service_name:
        os.environ.setdefault("OTEL_SERVICE_NAME", service_name)
    os.environ.setdefault("OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED", "true")

    try:
        trace = importlib.import_module("opentelemetry.trace")
        distro = importlib.import_module("opentelemetry.distro")
    except ImportError:
        print(
            "OTel enabled in config, but optional dependencies are missing. "
            "Install with: uv sync --extra otel",
            file=sys.stderr,
        )
        return None

    if hasattr(distro, "configure_opentelemetry"):
        distro.configure_opentelemetry()
    elif hasattr(distro, "OpenTelemetryDistro"):
        distro.OpenTelemetryDistro().configure()
    else:
        print(
            "OTel enabled but distro setup API was not found. "
            "Continuing without instrumentation.",
            file=sys.stderr,
        )
        return None
    if config.get("instrument_logging", True):
        try:
            logging_module = importlib.import_module(
                "opentelemetry.instrumentation.logging"
            )
            logging_module.LoggingInstrumentor().instrument(set_logging_format=False)
        except ImportError:
            print(
                "OTel logging instrumentation requested but missing dependency "
                "(opentelemetry-instrumentation-logging). Continuing without log "
                "instrumentation.",
                file=sys.stderr,
            )
    _TRACER = trace.get_tracer("wyrmcache.app")
    return _TRACER


def get_tracer() -> Any | None:
    return _TRACER


def start_span(
    tracer: Any | None,
    name: str,
    attributes: Dict[str, Any] | None = None,
) -> ContextManager[Any]:
    if tracer is None:
        return nullcontext()
    return tracer.start_as_current_span(name, attributes=attributes or {})


def mark_span_error(span: Any, exc: Exception) -> None:
    if span is None:
        return
    try:
        from opentelemetry.trace.status import Status, StatusCode

        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, str(exc)))
    except Exception:
        return


def _coerce_bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    raise ValueError(f"Config {field_name} must be a boolean when provided")
