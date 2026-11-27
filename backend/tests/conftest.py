"""pytest 公共设置：隔离外部依赖与本地状态。

三条硬约束：
1. 数据库指到临时目录，避免污染 backend/data/。
2. **强制清空 API Key**：backend/.env 里如果有 key，测试会真的打上游、变慢且花钱。
   需要 key 的单测自己用 monkeypatch 注入假值，并用 httpx.MockTransport 拦网络。
3. 测试环境关鉴权，便于直接连 WS。
"""
import os
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="deskpet-test-"))

# 必须先于 `import app.*` 执行（pytest 会先加载 conftest）
os.environ["DESKPET_DB_PATH"] = str(_TMP / "deskpet.db")
os.environ["DESKPET_DEVICE_TOKEN"] = ""
os.environ["DESKPET_DEEPSEEK_KEY"] = ""   # 覆盖后 .env 不会再写入（已存在则跳过）


@pytest.fixture(scope="session", autouse=True)
def initialized_database():
    # CRUD/pipeline 专项可单独运行，不再依赖先运行 HTTP 用例触发 lifespan 建表。
    from app.db import init_db

    init_db()
