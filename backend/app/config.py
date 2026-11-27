"""集中配置：环境变量优先，其次 backend/.env，最后默认值。

环境变量（都可选）：
  DESKPET_DEVICE_TOKEN    设备共享 token；留空=关闭鉴权（仅开发）
  DESKPET_DB_PATH         SQLite 路径，默认 backend/data/deskpet.db
  DESKPET_DEEPSEEK_KEY    DeepSeek API Key（T4 起需要）
  DESKPET_DEEPSEEK_BASE   API 基址，默认 https://api.deepseek.com
  DESKPET_DEEPSEEK_MODEL  分类与对话模型，默认 deepseek-flash
  DESKPET_ADMIN_TOKEN     管理页口令；空则自动生成到 data/manage-token.txt

`.env` 只是本地便捷方案（`KEY=VALUE` 一行一条，`#` 注释），不引入额外依赖；
真实部署请用 systemd Environment= 或环境变量，不要把 key 落到镜像/仓库里。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# backend/app/config.py -> backend/
BACKEND_ROOT = Path(__file__).resolve().parent.parent

# 音频参数（ADR-001 + 负责人 2026-11-18 决策 (a)）
#   上行：设备发 16k/mono/60ms Opus 包（上游固定）
#   下行：服务端发 24k/mono/20ms Opus 包，hello 的 frame_duration 必须回 20
AUDIO_UP_RATE = 16000
AUDIO_DOWN_RATE = 24000
AUDIO_UP_FRAME_MS = 60
AUDIO_DOWN_FRAME_MS = 20


def load_dotenv(path: Path | None = None) -> int:
    """把 backend/.env 读进 os.environ（已存在的环境变量优先，不覆盖）。

    返回实际写入的条目数，便于启动日志确认"到底读没读到"。
    """
    env_path = path or (BACKEND_ROOT / ".env")
    if not env_path.is_file():
        return 0
    written = 0
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key or key in os.environ:
            continue
        os.environ[key] = value
        written += 1
    return written


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name)
    return Path(raw) if raw else default


@dataclass
class Settings:
    device_token: str = ""
    public_host: str = ""            # 回给设备的回连地址（host:port）；空=按请求 Host 推断
    db_path: Path = field(default_factory=lambda: BACKEND_ROOT / "data" / "deskpet.db")
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    admin_token: str = ""
    hello_timeout_s: float = 10.0          # 上游要求 10s 内回 hello
    ctrl_ping_idle_s: float = 30.0         # 控制通道 30s 无 pong 设备会重连

    @property
    def auth_enabled(self) -> bool:
        return bool(self.device_token)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            device_token=os.environ.get("DESKPET_DEVICE_TOKEN", "").strip(),
            db_path=_env_path("DESKPET_DB_PATH", BACKEND_ROOT / "data" / "deskpet.db"),
            deepseek_api_key=os.environ.get("DESKPET_DEEPSEEK_KEY", "").strip(),
            deepseek_base_url=os.environ.get(
                "DESKPET_DEEPSEEK_BASE", "https://api.deepseek.com"
            ).rstrip("/"),
            deepseek_model=os.environ.get("DESKPET_DEEPSEEK_MODEL", "deepseek-flash").strip() or "deepseek-flash",
            admin_token=os.environ.get("DESKPET_ADMIN_TOKEN", "").strip(),
            public_host=os.environ.get("DESKPET_PUBLIC_HOST", "").strip(),
        )


# 导入即生效：先吃 .env（若存在），再构造 settings
load_dotenv()
settings = Settings.from_env()
