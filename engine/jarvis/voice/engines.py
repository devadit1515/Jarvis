"""Concrete local voice engines. Filled in from the Phase 0 voice benchmark
(docs/spike4_voice.md); returns None until the models are installed."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def build_local_pipeline(engine):
    log.info("local voice engines not installed yet; voice disabled")
    return None
