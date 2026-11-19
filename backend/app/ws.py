"""音频通道：`/ws?device_id=<id>`（照抄上游小智协议，ADR-002 §4.3）。

握手：设备发 hello → 服务端 10s 内回 hello（transport 必须是 websocket）。
语音：设备 `listen{state:start,mode:manual}` → 二进制 Opus 包 → `listen{state:stop}`
服务端回：`tts{state:start}` → 二进制 Opus 包 → `tts{state:stop}`

T3 只做到"能连、能收包、状态机正确"；真正 ASR/TTS 编排在 T4 的 pipeline.py。
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect

from . import protocol
from .config import AUDIO_DOWN_FRAME_MS, AUDIO_DOWN_RATE, AUDIO_UP_FRAME_MS, AUDIO_UP_RATE, settings
from .streamer import PacedSender

logger = logging.getLogger(__name__)

CLOSE_BAD_HELLO = 4001


@dataclass
class AudioSession:
    """一次 PTT 会话的统计（T2 真机验收要用这些数字核对采样率/帧数）。"""

    device_id: str
    session_id: str
    protocol_version: int
    packets: int = 0
    payload_bytes: int = 0
    listening: bool = False
    frame_sizes: list[int] = field(default_factory=list)
    # 本轮上行的裸 Opus 包（listen stop 时交给 pipeline 解码）
    payloads: list[bytes] = field(default_factory=list)
    # 播放取消：设备 abort 或新的 listen start 都会置位
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    speaking_task: asyncio.Task | None = None

    def add_packet(self, payload: bytes) -> None:
        self.packets += 1
        self.payload_bytes += len(payload)
        if len(self.frame_sizes) < 8:
            self.frame_sizes.append(len(payload))
        # 60 秒上限（60ms/包 → 1000 包），防御性截断
        if len(self.payloads) < 1000:
            self.payloads.append(payload)

    @property
    def estimated_ms(self) -> int:
        """按上行帧长估算语音时长（设备固定 60ms/包）。"""
        return self.packets * AUDIO_UP_FRAME_MS


async def speak_packets(ws: WebSocket, session: AudioSession, packets: list[bytes]) -> int:
    """把下行 Opus 包按 20ms 节奏推给设备（T4/T5 共用）。

    为什么不能一次灌完：设备解码队列只有 20 包（400ms），满了会**静默丢包**
    （firmware/main/audio/audio_service.cc:612 + application.cc:556）。
    见 app/streamer.py 与 ADR-001 §5、H10。
    """
    await ws.send_json(protocol.tts_message("start"))

    async def _send(payload: bytes) -> None:
        await ws.send_bytes(protocol.build_audio_frame(payload))

    sender = PacedSender(send=_send, frame_ms=AUDIO_DOWN_FRAME_MS, cancel=session.cancel_event)
    sent = await sender.run(packets)
    await ws.send_json(protocol.tts_message("stop"))
    logger.info(
        "device %s: downlink %d/%d packets (%d ms) cancelled=%s",
        session.device_id,
        sent,
        len(packets),
        sender.expected_ms,
        sender.cancelled,
    )
    return sent



async def handle_audio(ws: WebSocket) -> None:
    device_id = (ws.query_params.get("device_id") or "").strip()
    if not device_id:
        await ws.accept()
        await ws.close(code=CLOSE_BAD_HELLO)
        logger.warning("audio rejected: missing device_id")
        return

    await ws.accept()
    session: AudioSession | None = None
    try:
        hello = await _await_hello(ws)
        version, params = protocol.device_hello_fields(hello)
        session_id = protocol.new_session_id()
        await ws.send_json(
            protocol.server_hello(session_id, AUDIO_DOWN_RATE, AUDIO_DOWN_FRAME_MS)
        )
        session = AudioSession(device_id=device_id, session_id=session_id, protocol_version=version)
        logger.info(
            "audio hello: device=%s version=%s device_audio=%s -> server=%d/%dms",
            device_id,
            version,
            params,
            AUDIO_DOWN_RATE,
            AUDIO_DOWN_FRAME_MS,
        )

        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                break
            text = message.get("text")
            data = message.get("bytes")
            if text is not None:
                await _handle_json(ws, session, protocol.parse_json_message(text))
            elif data is not None:
                frame = protocol.parse_binary_frame(data)
                if frame.type == protocol.FRAME_TYPE_OPUS:
                    session.add_packet(frame.payload)
                else:
                    logger.warning("device %s: unexpected binary json frame", device_id)
    except WebSocketDisconnect:
        pass
    except asyncio.TimeoutError:
        logger.warning("audio hello timeout: device=%s", device_id)
        await _safe_close(ws, CLOSE_BAD_HELLO)
    except (ValueError, RuntimeError) as exc:
        logger.warning("audio protocol error: device=%s err=%s", device_id, exc)
    finally:
        if session is not None:
            logger.info(
                "audio session closed: device=%s sid=%s packets=%d bytes=%d est_ms=%d",
                session.device_id,
                session.session_id,
                session.packets,
                session.payload_bytes,
                session.estimated_ms,
            )


async def _await_hello(ws: WebSocket) -> dict:
    raw = await asyncio.wait_for(ws.receive_text(), timeout=settings.hello_timeout_s)
    hello = protocol.parse_json_message(raw)
    if hello.get("type") != "hello":
        raise ValueError(f"expected hello, got {hello.get('type')!r}")
    return hello


async def _handle_json(ws: WebSocket, session: AudioSession, msg: dict) -> None:
    mtype = msg.get("type")
    if mtype == "listen":
        state = msg.get("state")
        if state == "start":
            _cancel_playback(session)
            session.listening = True
            session.packets = 0
            session.payload_bytes = 0
            session.frame_sizes.clear()
            session.payloads.clear()
            logger.info("device %s: listen start (mode=%s)", session.device_id, msg.get("mode"))
        elif state == "stop":
            session.listening = False
            logger.info(
                "device %s: listen stop, received %d packets / %d bytes (~%d ms)",
                session.device_id,
                session.packets,
                session.payload_bytes,
                session.estimated_ms,
            )
            # 整条 pipeline（ASR→意图→数据→TTS→下行）放后台，接收循环继续处理 abort
            session.speaking_task = asyncio.create_task(_run_pipeline(ws, session))
        else:
            logger.info("device %s: listen state=%s", session.device_id, state)
    elif mtype == "abort":
        session.listening = False
        _cancel_playback(session)
        logger.info("device %s: abort (%s)", session.device_id, msg.get("reason"))
    elif mtype == "mcp":
        logger.info("device %s: mcp payload ignored in T3", session.device_id)
    else:
        logger.warning("device %s: unknown audio message %r", session.device_id, mtype)


def _cancel_playback(session: AudioSession) -> None:
    """置取消位并取消正在跑的播放任务（设备 abort / 新一轮 listen start）。"""
    session.cancel_event.set()
    task = session.speaking_task
    if task is not None and not task.done():
        task.cancel()
    session.speaking_task = None


async def _run_pipeline(ws: WebSocket, session: AudioSession) -> None:
    """跑一轮 pipeline；异常只记日志，绝不让后台任务把连接搞崩。"""
    from . import pipeline  # 延迟导入：pipeline 内部再反向引用本模块的 speak_packets

    try:
        result = await pipeline.handle_utterance(ws, session)
        logger.info(
            "pipeline done: device=%s intent=%s reply=%r packets=%d error=%s",
            session.device_id,
            result.intent,
            result.reply[:30],
            result.packets,
            result.error,
        )
    except asyncio.CancelledError:
        logger.info("device %s: pipeline cancelled", session.device_id)
        raise
    except Exception as exc:  # noqa: BLE001 - 后台任务必须吞掉一切
        logger.exception("device %s: pipeline crashed: %s", session.device_id, exc)




async def _safe_close(ws: WebSocket, code: int) -> None:
    try:
        await ws.close(code=code)
    except RuntimeError:
        pass
