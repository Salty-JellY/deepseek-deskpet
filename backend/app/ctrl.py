"""控制通道：`/api/v1/device/ctrl?device_id=<id>`（ADR-002 §4.2）。

设备 → 服务端：hello / ping / state / ack / event
服务端 → 设备：pong / ui.* / reminder / alarm.sync / toast / ota.offer / error

心跳由设备发起（20s），服务端只回 pong；30s 收不到 pong 由设备自己重连。
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from . import alarm_sync, protocol, snapshot, todos
from .config import settings
from .hub import hub
from .security import AuthError, check_bearer, require_device_id

logger = logging.getLogger(__name__)

# 关闭码：4001 握手失败；4003 鉴权失败（业务错误另走 error 消息）
CLOSE_BAD_HELLO = 4001
CLOSE_AUTH = 4003


async def _receive_json(ws: WebSocket, timeout_s: float) -> dict[str, Any]:
    import asyncio

    raw = await asyncio.wait_for(ws.receive_text(), timeout=timeout_s)
    return protocol.parse_json_message(raw)


async def handle_ctrl(ws: WebSocket) -> None:
    device_id: str | None = None
    registered = False
    try:
        # 鉴权在 accept 之前做：不合格直接断开，不建业务状态
        check_bearer(ws.headers.get("authorization"))
        device_id = require_device_id(ws.query_params.get("device_id"))
    except AuthError as exc:
        await ws.accept()
        await ws.send_json(protocol.ctrl_error(protocol.ErrorCode.AUTH_FAILED, str(exc)))
        await ws.close(code=CLOSE_AUTH)
        logger.warning("ctrl rejected: %s", exc)
        return

    await ws.accept()
    try:
        hello = await _receive_json(ws, settings.hello_timeout_s)
        if hello.get("type") != "hello":
            raise ValueError(f"expected hello, got {hello.get('type')!r}")

        await hub.touch(
            device_id,
            fw=_as_str(hello.get("fw")),
            board=_as_str(hello.get("board")),
            caps=[c for c in hello.get("caps", []) if isinstance(c, str)],
        )
        await hub.register_control(device_id, ws)
        registered = True
        logger.info(
            "ctrl online: device=%s fw=%s board=%s caps=%s tz=%s",
            device_id,
            hello.get("fw"),
            hello.get("board"),
            hello.get("caps"),
            hello.get("tz"),
        )

        # 连上/重连后立刻推全量快照
        for message in snapshot.snapshot_messages(device_id):
            await ws.send_json(message)

        while True:
            msg = await _receive_json(ws, timeout_s=settings.ctrl_ping_idle_s * 4)
            await _dispatch(device_id, msg, ws)
    except WebSocketDisconnect:
        pass
    except TimeoutError:
        logger.info("ctrl idle timeout: device=%s", device_id)
    except (ValueError, RuntimeError) as exc:
        logger.warning("ctrl protocol error: device=%s err=%s", device_id, exc)
        try:
            await ws.send_json(protocol.ctrl_error(protocol.ErrorCode.UPSTREAM_TIMEOUT, str(exc)))
        except RuntimeError:
            pass
    finally:
        if registered and device_id:
            alarm_sync.disconnected(device_id, ws)
            await hub.unregister_control(device_id, ws)
            logger.info("ctrl offline: device=%s", device_id)


async def _dispatch(device_id: str, msg: dict[str, Any], ws=None) -> None:
    mtype = msg.get("type")
    if mtype == "ping":
        ts = msg.get("ts")
        await hub.send_control(device_id, protocol.ctrl_pong(ts if isinstance(ts, int) else None))
    elif mtype == "state":
        await hub.touch(
            device_id,
            battery=_as_int(msg.get("battery")),
            charging=msg.get("charging") if isinstance(msg.get("charging"), bool) else None,
            rssi=_as_int(msg.get("rssi")),
            screen=_as_str(msg.get("screen")),
        )
    elif mtype == "todo.set":
        # 设备双击勾选/取消 → 写真源，然后把最新 ui.todo / ui.prompt 推回去。
        # 这是"界面勾选状态"的唯一真源，避免本地勾选被下一次快照刷掉。
        todo_id = _as_int(msg.get("id"))
        done = msg.get("done")
        if todo_id is None or not isinstance(done, bool):
            logger.warning("device %s: bad todo.set %r", device_id, msg)
            return
        updated = todos.set_done(device_id, todo_id, done)
        if updated is None:
            logger.warning("device %s: todo.set id=%s not found", device_id, todo_id)
            return
        for message in snapshot.snapshot_messages(device_id):
            if message["type"] in ("ui.todo", "ui.prompt"):
                await hub.send_control(device_id, message)
        logger.info("device %s: todo.set id=%s done=%s -> pushed ui.todo", device_id, todo_id, done)
    elif mtype == "ack":
        if msg.get("id") in ("alarm.sync", "alarm.result"):
            alarm_sync.receive(device_id, msg, ws)
            return
        # 确认卡 5s 撤销：设备回 ack{ok:false} → 删掉刚写入的待办（03 §5.5 推荐方案）
        ack_id = msg.get("id")
        ok = msg.get("ok")
        if ok is False and isinstance(ack_id, str) and ack_id.startswith("todo-"):
            try:
                todo_id = int(ack_id.split("-", 1)[1])
            except ValueError:
                logger.warning("device %s: bad ack id %r", device_id, ack_id)
                return
            removed = todos.remove(device_id, todo_id)
            for message in snapshot.snapshot_messages(device_id):
                if message["type"] in ("ui.todo", "ui.prompt"):
                    await hub.send_control(device_id, message)
            logger.info("device %s: undo todo %s -> removed=%s", device_id, todo_id, removed)
        else:
            logger.info("device %s ack: id=%s ok=%s", device_id, ack_id, ok)
    elif mtype == "event":
        logger.info("device %s event: %s=%s", device_id, msg.get("name"), msg.get("value"))
    else:
        logger.warning("device %s: unknown ctrl message type %r", device_id, mtype)


def _as_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
