"""OTel log export wiring: configure_telemetry() and the Celery worker hook.

opentelemetry-sdk 1.46 removed ``opentelemetry.sdk._logs.LoggingHandler`` (it moved
to opentelemetry-instrumentation-logging). Importing it from the old path raised
inside configure_telemetry's try block, so the whole setup was skipped silently:
no log export, no auto-instrumentation, no pool/business gauges.

These tests pin the contract: setup completes, and the root logger carries
exactly ONE OTel log handler (LoggingInstrumentor also installs one by default
since 0.66, which would export every record twice).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _otel_log_handlers() -> list[logging.Handler]:
    return [h for h in logging.getLogger().handlers if type(h).__name__ == "LoggingHandler"]


@pytest.fixture
def isolated_root_logger():
    """Restore root handlers and undo LoggingInstrumentor after each test."""
    root = logging.getLogger()
    saved = list(root.handlers)
    yield root
    from opentelemetry.instrumentation.logging import LoggingInstrumentor

    LoggingInstrumentor().uninstrument()
    root.handlers[:] = saved


class TestConfigureTelemetryLogHandler:
    def setup_method(self):
        import app.telemetry as _mod

        _mod._configured = False

    def teardown_method(self):
        import app.telemetry as _mod

        _mod._configured = False

    def test_setup_completes_with_exactly_one_otel_log_handler(self, isolated_root_logger):
        from app.telemetry import configure_telemetry

        settings = MagicMock()
        settings.otel_exporter_otlp_endpoint = "http://127.0.0.1:9"
        settings.app_env = "test"

        # Keep the test hermetic: no global providers, background exporter
        # threads or process-wide instrumentation leaking into other tests.
        with (
            patch("opentelemetry.trace.set_tracer_provider"),
            patch("opentelemetry.metrics.set_meter_provider"),
            patch("opentelemetry.logs.set_logger_provider"),
            patch("opentelemetry.sdk.trace.export.BatchSpanProcessor", MagicMock()),
            patch("opentelemetry.sdk.logs.export.BatchLogRecordProcessor", MagicMock()),
            patch("opentelemetry.sdk.metrics.MeterProvider", MagicMock()),
            patch("opentelemetry.instrumentation.sqlalchemy.SQLAlchemyInstrumentor.instrument"),
            patch("opentelemetry.instrumentation.httpx.HTTPXClientInstrumentor.instrument"),
            patch("opentelemetry.instrumentation.botocore.BotocoreInstrumentor.instrument"),
            patch("opentelemetry.instrumentation.celery.CeleryInstrumentor.instrument"),
            patch("app.metrics.register_pool_metrics"),
            patch("app.metrics.register_business_gauges"),
            patch("app.telemetry.log") as mock_log,
        ):
            configure_telemetry(settings)

        import app.telemetry as _mod

        mock_log.exception.assert_not_called()
        assert _mod._configured is True
        assert len(_otel_log_handlers()) == 1


class TestWorkerLoggingHook:
    def test_reattaches_exactly_one_otel_log_handler(self, isolated_root_logger):
        from app import celery_app

        settings = MagicMock()
        settings.otel_exporter_otlp_endpoint = "http://127.0.0.1:9"
        settings.log_level = "INFO"

        with patch.object(celery_app, "get_settings", return_value=settings):
            celery_app._configure_worker_logging()

        assert len(_otel_log_handlers()) == 1

    def test_no_otel_handler_without_endpoint(self, isolated_root_logger):
        from app import celery_app

        settings = MagicMock()
        settings.otel_exporter_otlp_endpoint = ""
        settings.log_level = "INFO"

        with patch.object(celery_app, "get_settings", return_value=settings):
            celery_app._configure_worker_logging()

        assert _otel_log_handlers() == []

    def test_handler_failure_is_logged_not_raised(self, isolated_root_logger):
        from app import celery_app

        settings = MagicMock()
        settings.otel_exporter_otlp_endpoint = "http://127.0.0.1:9"
        settings.log_level = "INFO"

        with (
            patch.object(celery_app, "get_settings", return_value=settings),
            patch(
                "opentelemetry.instrumentation.logging.handler.LoggingHandler",
                side_effect=RuntimeError("boom"),
            ),
            patch.object(celery_app, "log") as mock_log,
        ):
            celery_app._configure_worker_logging()  # must not raise

        mock_log.warning.assert_called_once()
        assert _otel_log_handlers() == []


_STARTUP_PROBE = """
import json, logging, os, sys
from app.config import get_settings
from app.logging_config import configure_logging
from app.telemetry import configure_telemetry
import app.telemetry as t

settings = get_settings()
configure_logging(settings.log_level)
configure_telemetry(settings)
if sys.argv[1] == "worker":
    from app import celery_app
    celery_app._configure_worker_logging()
n = sum(type(h).__name__ == "LoggingHandler" for h in logging.getLogger().handlers)
print("RESULT " + json.dumps({"configured": t._configured, "otel_log_handlers": n}), flush=True)
os._exit(0)  # skip the exporters' atexit flush against the unreachable endpoint
"""


@pytest.mark.parametrize("mode", ["api", "worker"])
def test_real_startup_path_end_to_end(mode):
    """Unpatched startup in a fresh interpreter (global OTel state can't leak)."""
    env = {**os.environ, "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9", "PYTHONPATH": str(BACKEND_DIR)}
    out = subprocess.run(
        [sys.executable, "-c", _STARTUP_PROBE, mode],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    lines = [ln for ln in out.stdout.splitlines() if ln.startswith("RESULT ")]
    assert lines, out.stdout + out.stderr
    result = json.loads(lines[-1].removeprefix("RESULT "))
    assert result == {"configured": True, "otel_log_handlers": 1}
