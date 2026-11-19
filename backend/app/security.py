"""鉴权：`Authorization: Bearer <device_token>`。

dev 模式下（DESKPET_DEVICE_TOKEN 为空）放行任何请求，并在启动日志里明示，
避免"以为有鉴权其实没有"。
"""
from __future__ import annotations

import hmac
import logging

from .config import settings

logger = logging.getLogger(__name__)


class AuthError(Exception):
    """鉴权失败，对应控制通道 error.code = auth_failed。"""


def check_bearer(header_value: str | None) -> None:
    """校验 Authorization 头；失败抛 AuthError。"""
    if not settings.auth_enabled:
        return
    if not header_value:
        raise AuthError("missing Authorization header")
    scheme, _, token = header_value.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise AuthError("Authorization must be 'Bearer <token>'")
    if not hmac.compare_digest(token.strip(), settings.device_token):
        raise AuthError("invalid device token")


def require_device_id(device_id: str | None) -> str:
    """设备标识来自 query 参数；目前要求非空（后续可校验 MAC 与 token 绑定）。"""
    if not device_id or not device_id.strip():
        raise AuthError("missing device_id")
    return device_id.strip()


def warn_if_open() -> None:
    if settings.auth_enabled:
        logger.info("device auth: enabled")
    else:
        logger.warning(
            "device auth: DISABLED (DESKPET_DEVICE_TOKEN is empty) - dev mode only"
        )
