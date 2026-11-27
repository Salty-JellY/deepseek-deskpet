"""协议编解码：音频通道（上游小智协议，照抄）+ 控制通道（本项目自定义）。

真源：firmware/main/protocols/{protocol.h,websocket_protocol.cc}
  - v3 帧头 = type(1) + reserved(1) + payload_size(2, **大端/htons**) + payload
  - v2 帧头 = version(2) type(2) reserved(4) timestamp(4) payload_size(4)，各字段大端
  - version=0（NVS 未写）= 裸 Opus，无帧头
  - 设备 hello：{type,version,features{...},transport,audio_params{format,sample_rate,channels,frame_duration}}
  - 服务端 hello：{type,transport:"websocket",session_id,audio_params{sample_rate,frame_duration}}
    —— transport 必须是 "websocket"；sample_rate/frame_duration 会被设备拿去做 SetDecodeSampleRate
"""
from __future__ import annotations

import json
import struct
import uuid
from dataclasses import dataclass
from enum import Enum
from typing import Any

# 帧类型（BinaryProtocol3.type）
FRAME_TYPE_OPUS = 0
FRAME_TYPE_JSON = 1

V3_HEADER = struct.Struct(">BBH")          # type, reserved, payload_size
V2_HEADER = struct.Struct(">HHIII")        # version, type, reserved, timestamp, payload_size


class ErrorCode(str, Enum):
    """控制通道 error.code（ADR-002 §4.4）"""

    AUTH_FAILED = "auth_failed"
    RATE_LIMITED = "rate_limited"
    UPSTREAM_TIMEOUT = "upstream_timeout"
    ASR_EMPTY = "asr_empty"
    INTENT_LOW_CONF = "intent_low_conf"
    STORAGE_ERROR = "storage_error"


@dataclass(frozen=True)
class Frame:
    """解析后的一帧。version=0 表示裸 Opus（无头）。"""

    version: int
    type: int
    payload: bytes


def parse_binary_frame(data: bytes) -> Frame:
    """解析设备上行二进制帧。

    优先按 v3 探测（头 4 字节且 payload_size 自洽），其次 v2，最后退化为裸 Opus。
    设备实际只发一种版本（NVS websocket/version 决定），探测失败也不会误判，
    因为 size 自洽是强约束。
    """
    if len(data) >= V3_HEADER.size:
        ftype, _reserved, size = V3_HEADER.unpack_from(data, 0)
        if ftype in (FRAME_TYPE_OPUS, FRAME_TYPE_JSON) and size == len(data) - V3_HEADER.size:
            return Frame(version=3, type=ftype, payload=data[V3_HEADER.size:])

    if len(data) >= V2_HEADER.size:
        version, ftype, _reserved, _ts, size = V2_HEADER.unpack_from(data, 0)
        if version == 2 and ftype in (FRAME_TYPE_OPUS, FRAME_TYPE_JSON) and size == len(data) - V2_HEADER.size:
            return Frame(version=2, type=ftype, payload=data[V2_HEADER.size:])

    return Frame(version=0, type=FRAME_TYPE_OPUS, payload=data)


def build_audio_frame(payload: bytes, ftype: int = FRAME_TYPE_OPUS) -> bytes:
    """构造下行 v3 二进制帧（payload_size 大端）。"""
    if len(payload) > 0xFFFF:
        raise ValueError(f"payload too large for v3 header: {len(payload)}")
    return V3_HEADER.pack(ftype, 0, len(payload)) + payload


def new_session_id() -> str:
    return uuid.uuid4().hex


# --------------------------------------------------------------------------
# 音频通道 JSON
# --------------------------------------------------------------------------


def server_hello(session_id: str, sample_rate: int, frame_duration: int) -> dict[str, Any]:
    """服务端 hello：设备按 audio_params 决定解码采样率与帧长。"""
    return {
        "type": "hello",
        "transport": "websocket",
        "session_id": session_id,
        "audio_params": {
            "format": "opus",
            "sample_rate": sample_rate,
            "channels": 1,
            "frame_duration": frame_duration,
        },
    }


def tts_message(state: str, text: str | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"type": "tts", "state": state}
    if text is not None:
        msg["text"] = text
    return msg


def stt_message(text: str) -> dict[str, Any]:
    return {"type": "stt", "text": text}


def llm_message(text: str, emotion: str = "neutral") -> dict[str, Any]:
    return {"type": "llm", "text": text, "emotion": emotion}


def parse_json_message(raw: str | bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid json: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("json message must be an object")
    return value


def device_hello_fields(msg: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """从设备 hello 里取 version 与 audio_params（缺失给默认值）。"""
    version = msg.get("version")
    version = int(version) if isinstance(version, (int, float)) else 0
    params = msg.get("audio_params")
    return version, params if isinstance(params, dict) else {}


# --------------------------------------------------------------------------
# 控制通道 JSON（ADR-002 §4.2）
# --------------------------------------------------------------------------


def ctrl_pong(ts: int | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"type": "pong"}
    if ts is not None:
        msg["ts"] = ts
    return msg


def ctrl_error(code: ErrorCode | str, message: str) -> dict[str, Any]:
    return {
        "type": "error",
        "code": code.value if isinstance(code, ErrorCode) else str(code),
        "msg": message,
    }


def ctrl_toast(level: str, text: str) -> dict[str, Any]:
    return {"type": "toast", "level": level, "text": text}


def ui_prompt(text: str) -> dict[str, Any]:
    return {"type": "ui.prompt", "text": text}


def ui_todo(
    items: list[dict[str, Any]], date: str, *,
    total: int | None = None, open_count: int | None = None,
) -> dict[str, Any]:
    message = {"type": "ui.todo", "date": date, "items": items}
    if total is not None:
        message["total"] = total
    if open_count is not None:
        message["open_count"] = open_count
    return message


def ui_calendar(month: str, events: list[dict[str, Any]], days: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"type": "ui.calendar", "month": month, "events": events, "days": days or []}


def ui_weather(payload: dict[str, Any], stale: bool = False) -> dict[str, Any]:
    msg = {"type": "ui.weather", "stale": stale}
    msg.update(payload)
    return msg


def alarm_sync(version: int, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "alarm.sync", "version": version, "items": items}
