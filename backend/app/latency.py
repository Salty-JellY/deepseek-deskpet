"""每轮固定数量的耗时观测；不改变会话、协议或下行节奏。"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import json
import logging
import secrets
from time import monotonic as clock

logger = logging.getLogger(__name__)
_active: ContextVar[RoundTiming | None] = ContextVar("voice_timing", default=None)


class RoundTiming:
    def __init__(self, session):
        entered = clock()
        submitted = getattr(session, "submitted_at", None)
        self.started = submitted if submitted is not None else entered
        self.fields = {
            "trace": secrets.token_hex(4), "device": session.device_id,
            "round": getattr(session, "round_id", 0),
            "queue_ms": max(0, round((entered - self.started) * 1000)),
        }
        self.starts: dict[str, float] = {}

    def first_audio(self):
        if "first_audio_ms" not in self.fields:
            self.fields["first_audio_ms"] = max(0, round((clock() - self.started) * 1000))
            logger.info("voice first_audio: %s", json.dumps({key: self.fields[key] for key in
                        ("trace", "device", "round", "first_audio_ms")}, ensure_ascii=True))

    def first_tts_chunk(self):
        started = self.starts.get("tts")
        if started is not None and "tts_first_chunk_ms" not in self.fields:
            self.fields["tts_first_chunk_ms"] = max(0, round((clock() - started) * 1000))

    def finish(self, outcome):
        self.fields["outcome"] = outcome
        self.fields["total_ms"] = max(0, round((clock() - self.started) * 1000))
        logger.info("voice timing: %s", json.dumps(self.fields, ensure_ascii=True, sort_keys=True))
        return dict(self.fields)


@contextmanager
def stage(name: str):
    timing = _active.get()
    if timing is None:
        yield
        return
    started = clock()
    timing.starts[name] = started
    try:
        yield
    finally:
        key = name + "_ms"
        timing.fields[key] = timing.fields.get(key, 0) + max(0, round((clock() - started) * 1000))


def first_audio():
    timing = _active.get()
    if timing is not None:
        timing.first_audio()


def first_tts_chunk():
    timing = _active.get()
    if timing is not None:
        timing.first_tts_chunk()


def trace_round(function):
    @wraps(function)
    async def wrapped(ws, session):
        timing = RoundTiming(session)
        token = _active.set(timing)
        result = None
        outcome = "crashed"
        try:
            result = await function(ws, session)
            outcome = ("cancelled" if session.cancel_event.is_set() else
                       "error" if result.error is not None else
                       "ok" if result.packets > 0 else "no_audio")
            return result
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            try:
                fields = timing.finish(outcome)
                if result is not None:
                    result.extra["timing"] = fields
            finally:
                _active.reset(token)
    return wrapped
