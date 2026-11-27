"""真实 SQLite + HTTP 的管理页契约，不调用真实语音/模型服务。"""
import io
import wave

import pytest
from fastapi.testclient import TestClient

from app import db, manage, profiles
from app.config import settings
from app.main import app

AUTH = {"Authorization": "Bearer manage-test-token"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from app import main

    monkeypatch.setattr(settings, "db_path", tmp_path / "manage.db")
    monkeypatch.setattr(settings, "admin_token", "manage-test-token")
    db.init_db()

    async def no_weather(*args, **kwargs):
        return None, True

    monkeypatch.setattr(main.weather, "refresh", no_weather)
    with TestClient(app) as value:
        yield value


def update(client, device="manage-device", revision=0, **changes):
    value = profiles.DEFAULT_PROFILE.model_dump()
    value.update(changes)
    return client.put(f"/api/manage/profile?device_id={device}", json={**value, "revision": revision}, headers=AUTH)


def wav_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\0\0" * 2400)
    return output.getvalue()


def test_page_and_local_assets_need_no_secret_and_have_safe_headers(client):
    response = client.get("/manage")
    assert response.status_code == 200
    assert "助手设置" in response.text
    assert "manage-test-token" not in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/manage/manage.js").status_code == 200
    assert client.get("/manage/manage.css").status_code == 200
    assert client.get("/manage/../.env").status_code == 404


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/overview", None), ("GET", "/profile?device_id=dev", None),
    ("PUT", "/profile?device_id=dev", {}), ("POST", "/profile/reset?device_id=dev", {"revision": 0}),
    ("POST", "/memory/clear?device_id=dev", {"revision": 0}),
    ("POST", "/voice-preview", {"voice_id": "tide", "text": "你好"}),
])
def test_all_management_operations_require_independent_admin_token(client, method, path, body):
    assert client.request(method, "/api/manage" + path, json=body).status_code == 401
    assert client.request(method, "/api/manage" + path, json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_profile_save_is_persistent_device_isolated_and_versioned(client):
    saved = update(client, name="小鲸", persona="说话温柔，叫我船长。", voice_id="tide", thinking=False, reply_limit=120, todo_write=False)
    assert saved.status_code == 200
    value = saved.json()
    assert value["revision"] == 1 and value["profile"]["voice_id"] == "tide"
    assert profiles.get("manage-device").profile.name == "小鲸"
    assert client.get("/api/manage/profile?device_id=other", headers=AUTH).json()["profile"] == profiles.DEFAULT_PROFILE.model_dump()
    assert profiles.get("manage-device").revision == 1
    assert update(client, revision=0, name="过期页面").status_code == 409
    assert profiles.get("manage-device").profile.name == "小鲸"


@pytest.mark.parametrize("changes", [
    {"voice_id": "made-up"}, {"reply_limit": 79}, {"reply_limit": 401}, {"reply_limit": True},
    {"persona": "字" * 2001}, {"thinking": "false"}, {"name": "   "}, {"unexpected": "field"},
])
def test_invalid_configuration_is_rejected_without_writing(client, changes):
    assert update(client, **changes).status_code == 422
    assert profiles.get("manage-device").revision == 0


def test_cross_origin_bearer_request_is_rejected(client):
    response = client.post("/api/manage/memory/clear?device_id=dev", json={"revision": 0}, headers={**AUTH, "Origin": "http://elsewhere.invalid"})
    assert response.status_code == 403
    assert profiles.get("dev").revision == 0


def test_save_reset_and_clear_invalidate_old_inflight_revision(client):
    device = "memory-manage"
    manage.conversations.remember(device, "旧问题", "旧回答")
    saved = update(client, device=device, name="小鲸").json()
    assert manage.conversations.history(device) == []
    assert not profiles.is_current(device, 0)
    manage.conversations.remember(device, "新问题", "新回答")
    cleared = client.post(f"/api/manage/memory/clear?device_id={device}", json={"revision": saved["revision"]}, headers=AUTH).json()
    assert cleared["revision"] == 2 and cleared["profile"]["name"] == "小鲸"
    assert not profiles.is_current(device, 1)
    assert manage.conversations.history(device) == []
    reset = client.post(f"/api/manage/profile/reset?device_id={device}", json={"revision": 2}, headers=AUTH).json()
    assert reset["profile"] == profiles.DEFAULT_PROFILE.model_dump()
    assert reset["revision"] == 3


def test_admin_token_generated_once_without_logging_or_replacing(client, monkeypatch, caplog):
    monkeypatch.setattr(settings, "admin_token", "")
    first = manage.admin_token()
    assert len(first) >= 24
    assert manage.admin_token() == first
    assert manage.token_path().read_text(encoding="utf-8").strip() == first
    assert first not in caplog.text


def test_profile_capacity_is_bounded_and_existing_profiles_still_update(client):
    for index in range(profiles.MAX_PROFILES):
        assert update(client, device=f"limited-{index}").status_code == 200
    assert update(client, device="over-limit").status_code == 422
    assert update(client, device="limited-0", revision=1, name="新名称").status_code == 200


def test_voice_preview_uses_selected_voice_and_does_not_save_profile(client, monkeypatch):
    calls = []

    async def stream(text, **kwargs):
        calls.append((text, kwargs))
        yield wav_bytes()

    monkeypatch.setattr(manage.tts, "stream_pcm", stream)
    response = client.post("/api/manage/voice-preview", json={"voice_id": "tide", "text": "你好"}, headers=AUTH)
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF")
    assert calls == [("你好", {"voice_id": "tide", "fmt": "wav"})]
    assert profiles.get("manage-device").revision == 0


@pytest.mark.parametrize("kind", ["invalid", "oversized", "provider_error"])
def test_bad_voice_response_is_bounded_and_reported(client, monkeypatch, kind):
    async def stream(*args, **kwargs):
        if kind == "provider_error":
            from app.protocol import ErrorCode
            raise manage.tts.TtsError(ErrorCode.UPSTREAM_TIMEOUT, "failed")
        yield b"x" * (2 * 1024 * 1024 + 1) if kind == "oversized" else b"bad"

    monkeypatch.setattr(manage.tts, "stream_pcm", stream)
    response = client.post("/api/manage/voice-preview", json={"voice_id": "stella", "text": "你好"}, headers=AUTH)
    assert response.status_code == 502


@pytest.mark.parametrize("body", [{"voice_id": "unknown", "text": "你好"}, {"voice_id": "tide", "text": "字" * 81}, {"voice_id": "tide", "text": "  "}])
def test_invalid_preview_is_rejected_before_provider_call(client, monkeypatch, body):
    async def unexpected(*args, **kwargs):
        pytest.fail("Invalid preview must not call provider")
        yield b""

    monkeypatch.setattr(manage.tts, "stream_pcm", unexpected)
    assert client.post("/api/manage/voice-preview", json=body, headers=AUTH).status_code == 422


@pytest.mark.asyncio
async def test_preview_rejects_parallel_generation_instead_of_queueing(monkeypatch):
    import asyncio
    from fastapi import HTTPException

    started, release = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(manage, "preview_lock", asyncio.Lock())

    async def stream(*args, **kwargs):
        started.set()
        await release.wait()
        yield wav_bytes()

    monkeypatch.setattr(manage.tts, "stream_pcm", stream)
    body = manage.VoicePreview(voice_id="stella", text="你好")
    first = asyncio.create_task(manage.voice_preview(body))
    await asyncio.wait_for(started.wait(), 1)
    try:
        with pytest.raises(HTTPException) as error:
            await manage.voice_preview(body)
        assert error.value.status_code == 429
    finally:
        release.set()
        await first
    assert not manage.preview_lock.locked()


@pytest.mark.asyncio
async def test_preview_timeout_cancels_provider_and_releases_slot(monkeypatch):
    import asyncio
    from fastapi import HTTPException

    cleaned = asyncio.Event()
    monkeypatch.setattr(manage, "preview_lock", asyncio.Lock())
    monkeypatch.setattr(manage, "PREVIEW_TIMEOUT_S", .05)

    async def stream(*args, **kwargs):
        try:
            await asyncio.Event().wait()
            yield b""
        finally:
            cleaned.set()

    monkeypatch.setattr(manage.tts, "stream_pcm", stream)
    with pytest.raises(HTTPException) as error:
        await manage.voice_preview(manage.VoicePreview(voice_id="tide", text="你好"))
    assert error.value.status_code == 504
    assert cleaned.is_set() and not manage.preview_lock.locked()
