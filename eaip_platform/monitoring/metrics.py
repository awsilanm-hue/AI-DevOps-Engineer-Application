"""
Platform monitoring — structured logging and metrics.
In v1: emits to structured log. Future: Prometheus, Grafana.
"""
from __future__ import annotations
import json
import logging
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass


def configure_logging(level: str = "INFO", json_format: bool = False) -> None:
    handler = logging.StreamHandler(sys.stdout)
    if json_format:
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({
            "ts": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        })


@dataclass
class AgentRunMetrics:
    run_id: str
    application: str
    repo_url: str
    status: str
    iterations: int
    llm_calls: int
    tool_calls: int
    total_tokens: int
    duration_seconds: float
    confidence_score: float | None = None
    error_message: str | None = None


class MetricsCollector:
    _logger = logging.getLogger("eaip.metrics")

    def record_run(self, metrics: AgentRunMetrics) -> None:
        self._logger.info("agent_run %s", json.dumps(asdict(metrics)))

    @contextmanager
    def timed_operation(self, operation: str):
        start = time.monotonic()
        try:
            yield
        finally:
            elapsed = time.monotonic() - start
            self._logger.debug("operation=%s duration=%.3fs", operation, elapsed)


metrics = MetricsCollector()
