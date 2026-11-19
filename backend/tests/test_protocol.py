"""协议层单测：帧格式与 hello 契约必须与固件源码一致。

对齐依据：firmware/main/protocols/{protocol.h,websocket_protocol.cc}
"""
import json
import struct

import pytest

from app import protocol


def test_v3_frame_roundtrip():
    payload = b"\x01\x02\x03opus"
    raw = protocol.build_audio_frame(payload)
    # 大端 payload_size（固件用 htons）
    ftype, reserved, size = struct.unpack(">BBH", raw[:4])
    assert (ftype, reserved, size) == (0, 0, len(payload))
    frame = protocol.parse_binary_frame(raw)
    assert frame.version == 3
    assert frame.type == protocol.FRAME_TYPE_OPUS
    assert frame.payload == payload


def test_v2_frame_parsed():
    payload = b"old-protocol"
    header = struct.pack(">HHIII", 2, 0, 0, 1234, len(payload))
    frame = protocol.parse_binary_frame(header + payload)
    assert frame.version == 2
    assert frame.payload == payload


def test_raw_opus_fallback():
    """version=0（NVS 未写）时设备发裸 Opus，没有帧头。"""
    payload = b"\xf8\xff\xfe"  # 任意非帧头字节
    frame = protocol.parse_binary_frame(payload)
    assert frame.version == 0
    assert frame.payload == payload


def test_oversized_payload_rejected():
    with pytest.raises(ValueError):
        protocol.build_audio_frame(b"\x00" * 0x10000)


def test_server_hello_matches_device_expectations():
    """设备顺序：transport 必须是 websocket；audio_params 的 rate/duration 会被采纳。"""
    msg = protocol.server_hello("sid123", 24000, 20)
    assert msg["type"] == "hello"
    assert msg["transport"] == "websocket"
    assert msg["session_id"] == "sid123"
    assert msg["audio_params"]["sample_rate"] == 24000
    assert msg["audio_params"]["frame_duration"] == 20
    # 必须能被 json 序列化（WS 文本帧）
    json.dumps(msg)


def test_device_hello_fields_defaults():
    version, params = protocol.device_hello_fields({"type": "hello"})
    assert version == 0 and params == {}
    version, params = protocol.device_hello_fields(
        {"type": "hello", "version": 3, "audio_params": {"sample_rate": 16000, "frame_duration": 60}}
    )
    assert version == 3
    assert params["frame_duration"] == 60


def test_parse_invalid_json():
    with pytest.raises(ValueError):
        protocol.parse_json_message("{not json")
    with pytest.raises(ValueError):
        protocol.parse_json_message("[1,2,3]")


def test_error_code_values():
    """ADR-002 §4.4 的错误码是对外契约，改动需同步文档。"""
    assert {c.value for c in protocol.ErrorCode} == {
        "auth_failed",
        "rate_limited",
        "upstream_timeout",
        "asr_empty",
        "intent_low_conf",
        "storage_error",
    }
