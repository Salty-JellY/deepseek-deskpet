"""设备引导接口（/xiaozhi/ota/）测试：设备据返回的 websocket 段切换到自建后端。"""
from app.config import settings


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_ota_bootstrap_returns_our_websocket():
    client = _client()
    resp = client.post(
        "/xiaozhi/ota/",
        headers={"device-id": "aa:bb:cc:dd:ee:ff", "activation-version": "1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["websocket"]["url"].startswith(("ws://", "wss://"))
    assert body["websocket"]["url"].endswith("/ws")
    assert body["websocket"]["token"]
    assert body["websocket"]["version"] == 3
    # 明确不做固件升级
    assert body["firmware"]["url"] == ""
    assert body["server_time"]["timezone_offset"] == 480


def test_ota_bootstrap_honours_public_host(monkeypatch):
    client = _client()
    monkeypatch.setattr(settings, "public_host", "192.168.6.147:8000")
    body = client.post("/xiaozhi/ota/").json()
    assert body["websocket"]["url"] == "ws://192.168.6.147:8000/ws"


def test_ota_accepts_get_too():
    client = _client()
    resp = client.get("/xiaozhi/ota/")
    assert resp.status_code == 200
    assert resp.json()["websocket"]["url"].endswith("/ws")
