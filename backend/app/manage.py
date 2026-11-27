"""局域网助手管理页：独立口令、每设备配置、短句试听；无额外服务。"""
from __future__ import annotations

import asyncio
import hmac
import os
import secrets
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import profiles, tts
from .config import settings
from .conversation import conversations
from .hub import hub

STATIC = Path(__file__).resolve().parent / "static"
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
PAGE_HEADERS = {
    **HEADERS,
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}
router = APIRouter()
preview_lock = asyncio.Lock()
PREVIEW_TIMEOUT_S = 20
PREVIEW_MAX_BYTES = 2 * 1024 * 1024


def token_path() -> Path:
    return settings.db_path.parent / "manage-token.txt"


def admin_token() -> str:
    if settings.admin_token:
        return settings.admin_token
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        token = path.read_text(encoding="utf-8").strip()
    else:
        token = secrets.token_urlsafe(24)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(token + "\n")
    if not token:
        raise RuntimeError("管理口令文件为空，请重新设置 DESKPET_ADMIN_TOKEN")
    return token


async def authorize(request: Request, response: Response) -> None:
    response.headers.update(HEADERS)
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.strip().encode(), admin_token().encode()):
        raise HTTPException(401, "管理口令不正确", headers={**HEADERS, "WWW-Authenticate": "Bearer"})
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "请从管理页所在地址操作", headers=HEADERS)


api = APIRouter(prefix="/api/manage", dependencies=[Depends(authorize)])


@router.get("/manage", include_in_schema=False)
@router.get("/manage/", include_in_schema=False)
async def page():
    return FileResponse(STATIC / "manage.html", headers=PAGE_HEADERS)


@router.get("/manage/manage.js", include_in_schema=False)
async def javascript():
    return FileResponse(STATIC / "manage.js", media_type="text/javascript", headers=HEADERS)


@router.get("/manage/manage.css", include_in_schema=False)
async def stylesheet():
    return FileResponse(STATIC / "manage.css", media_type="text/css", headers=HEADERS)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)


class ProfileUpdate(profiles.AssistantProfile):
    revision: int = Field(ge=0)


class VoicePreview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    voice_id: Literal["stella", "tide"]
    text: str = Field(min_length=1, max_length=80)


def device(value: str) -> str:
    value = value.strip()
    if not value:
        raise HTTPException(422, "请选择设备")
    return value


def state_payload(device_id: str, state: profiles.ProfileState) -> dict:
    return {"device_id": device_id, "revision": state.revision, "profile": state.profile.model_dump()}


def replace(device_id: str, value: profiles.AssistantProfile, revision: int) -> dict:
    try:
        state = profiles.save(device_id, value, revision)
    except profiles.ProfileConflict as exc:
        raise HTTPException(409, str(exc), headers=HEADERS) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc), headers=HEADERS) from exc
    # async 路由中这两步间没有 await，与流水线的版本校验/记忆回写在单 worker 内串行。
    conversations.clear(device_id)
    return state_payload(device_id, state)


@api.get("/overview")
async def overview():
    online = hub.online_devices()
    known = list(dict.fromkeys(online + profiles.known_devices()))[:32]
    return {
        "devices": [{"device_id": item, "online": item in online} for item in known],
        "defaults": profiles.DEFAULT_PROFILE.model_dump(),
        "model": settings.deepseek_model,
        "voices": [{"id": "stella", "name": "海星 · 女声"}, {"id": "tide", "name": "暗潮 · 男声"}],
    }


@api.get("/profile")
async def get_profile(device_id: str = Query(min_length=1, max_length=128)):
    device_id = device(device_id)
    return state_payload(device_id, profiles.get(device_id))


@api.put("/profile")
async def save_profile(body: ProfileUpdate, device_id: str = Query(min_length=1, max_length=128)):
    return replace(device(device_id), profiles.AssistantProfile.model_validate(body.model_dump(exclude={"revision"})), body.revision)


@api.post("/profile/reset")
async def reset_profile(body: Revision, device_id: str = Query(min_length=1, max_length=128)):
    return replace(device(device_id), profiles.DEFAULT_PROFILE, body.revision)


@api.post("/memory/clear")
async def clear_memory(body: Revision, device_id: str = Query(min_length=1, max_length=128)):
    device_id = device(device_id)
    # 清记忆也递增持久版本，使已在等待模型/TTS 的旧轮次无法重新填回历史。
    current = profiles.get(device_id)
    return replace(device_id, current.profile, body.revision)


@api.post("/voice-preview")
async def voice_preview(body: VoicePreview):
    if not body.text.strip():
        raise HTTPException(422, "请输入试听文字", headers=HEADERS)
    if preview_lock.locked():
        raise HTTPException(429, "正在生成试听，请稍后再试", headers=HEADERS)
    async with preview_lock:
        try:
            async with asyncio.timeout(PREVIEW_TIMEOUT_S):
                data = bytearray()
                async for chunk in tts.stream_pcm(body.text, voice_id=body.voice_id, fmt="wav"):
                    if len(data) + len(chunk) > PREVIEW_MAX_BYTES:
                        raise HTTPException(502, "试听音频超过容量限制", headers=HEADERS)
                    data.extend(chunk)
                wav = bytes(data)
        except TimeoutError as exc:
            raise HTTPException(504, "试听超时，请稍后再试", headers=HEADERS) from exc
        except tts.TtsError as exc:
            raise HTTPException(502, "语音服务暂时不可用", headers=HEADERS) from exc
    if len(wav) < 44 or not wav.startswith(b"RIFF") or wav[8:12] != b"WAVE":
        raise HTTPException(502, "试听音频无效", headers=HEADERS)
    return Response(wav, media_type="audio/wav", headers=HEADERS)


router.include_router(api)
