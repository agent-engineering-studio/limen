"""Structured logging configuration via structlog.

Call :func:`configure_logging` exactly once at the entry point (CLI, web app,
worker). Library code must only call ``structlog.get_logger(__name__)``.
"""

from __future__ import annotations

import logging
import sys
from typing import TextIO

import structlog
from structlog.types import Processor


def configure_logging(
    level: str = "INFO", json_output: bool = False, stream: TextIO | None = None
) -> None:
    """Configure stdlib + structlog logging.

    Args:
        level: Log level name (``"INFO"``, ``"DEBUG"``, ...).
        json_output: If true, emit JSON-formatted logs (good for production).
        stream: Where logs go; stdout when omitted.
    """
    uscita = stream if stream is not None else sys.stdout
    logging.basicConfig(
        format="%(message)s",
        stream=uscita,
        level=level.upper(),
    )
    # httpx scrive a INFO ogni richiesta con l'URL intero, query compresa: il
    # token di EGMS (`?id=`), la chiave FIRMS nel percorso, le firme degli URL
    # S3 del radar DPC finivano nei log del worker. Gli errori restano: li
    # riportano le integrazioni, con un'etichetta e senza l'URL.
    for rumoroso in ("httpx", "httpcore"):
        logging.getLogger(rumoroso).setLevel(
            max(logging.WARNING, logging.getLevelName(level.upper()))
        )
    # Il client llama.cpp di limen-agents scrive il suo `llm.usage` a INFO, senza
    # i token di ragionamento: Limen scrive il proprio, completo
    # (`llm_factory.llamacpp_factory`), e due righe per chiamata sarebbero troppe.
    logging.getLogger("limen_agents.llm.selfhosted").setLevel(
        max(logging.WARNING, logging.getLevelName(level.upper()))
    )

    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if json_output
        else structlog.dev.ConsoleRenderer(colors=uscita.isatty())
    )

    structlog.configure(
        processors=[*shared, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=uscita),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger bound to ``name``."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger
