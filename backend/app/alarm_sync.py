"""Bounded control-connection scoped alarm ACKs; no retry/background task."""
import asyncio
import logging
from fastapi import WebSocketDisconnect
from . import alarms
from .hub import hub

TIMEOUT = 5.0
_waiters = {}
logger = logging.getLogger(__name__)

def supported(device):
    state = hub.snapshot_state(device)
    return bool(state and "alarm.v1" in state.caps and hub.control_online(device))

def disconnected(device, ws):
    entry = _waiters.get(device)
    if entry and entry[0] is ws and not entry[2].done():
        entry[2].set_result(None)

def receive(device, msg, ws):
    if msg.get("id") == "alarm.sync":
        if ws is hub.control_socket(device):
            logger.info("alarm sync ack: device=%s version=%s ok=%s clock_valid=%s volume=%s", device, msg.get("version"), msg.get("ok"), msg.get("clock_valid"), msg.get("volume"))
        entry = _waiters.get(device)
        if entry and entry[0] is ws and ws is hub.control_socket(device) and type(msg.get("version")) is int and msg["version"] == entry[1] and type(msg.get("ok")) is bool and not entry[2].done():
            entry[2].set_result(msg)
    elif msg.get("id") == "alarm.result" and ws is hub.control_socket(device):
        accepted = alarms.record_result(device, msg.get("alarm_id"), msg.get("scheduled_at"), msg.get("status"))
        logger.info("alarm result: device=%s id=%s scheduled=%s status=%s accepted=%s", device, msg.get("alarm_id"), msg.get("scheduled_at"), msg.get("status"), accepted)

async def push(device, expected_version):
    ws = hub.control_socket(device)
    if not supported(device) or ws is None or device in _waiters or len(_waiters) >= 16:
        return None
    version, items = alarms.snapshot(device)
    if version != expected_version:
        return None
    future = asyncio.get_running_loop().create_future()
    entry = (ws, version, future)
    _waiters[device] = entry
    try:
        if ws is not hub.control_socket(device):
            return None
        async with asyncio.timeout(TIMEOUT):
            await ws.send_json(alarms.message(version, items))
            logger.info("alarm sync sent: device=%s version=%s count=%s", device, version, len(items))
            return await future
    except (TimeoutError, ConnectionError, OSError, RuntimeError, WebSocketDisconnect):
        return None
    finally:
        if _waiters.get(device) is entry:
            del _waiters[device]
        if not future.done():
            future.cancel()

def receipt(ack):
    if not ack or ack.get("ok") is not True:
        return "后端已保存，设备尚未确认；旧设置可能仍生效，暂不能保证按新设置响铃。"
    if ack.get("clock_valid") is not True:
        return "设备已保存，但尚未校时，暂不能按时响铃。"
    if type(ack.get("volume")) is not int or not 0 <= ack["volume"] <= 100:
        return "设备已保存，音量状态未确认。"
    return "设备已确认保存。" + ("当前静音，届时仅显示提醒。" if ack["volume"] == 0 else "")
