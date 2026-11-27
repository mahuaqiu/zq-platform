"""refresh_token 回归测试。

1. Authorization 头解析：头缺失 / 为空 / 只有 scheme 时必须返回 401（通过 None 值触发），
   而不是抛 AttributeError / IndexError 导致 500。
2. 刷新不轮换：refresh token 有效期内可重复使用，避免主窗口与远程弹窗
   等多个页面上下文各自刷新时互相作废对方持有的 token（约30分钟互踢下线）。
"""

# core.auth.api 引入 User 模型但不含其 relationship 链依赖的 Dept/Role/Menu 等模型。
# 与生产一致地导入 core.router（全量路由 → 全量模型注册），
# 避免 SQLAlchemy 懒配置 mapper 时 "Dept/Role/Menu is not defined" 的导入顺序问题
import core.router  # noqa: F401

import pytest
from datetime import timedelta
from fastapi import HTTPException, Request
from unittest.mock import AsyncMock

from app.config import settings
from utils.security import create_refresh_token, verify_access_token

from core.auth.api import _extract_refresh_token, refresh_token, REFRESH_TOKEN_PREFIX


class TestExtractRefreshToken:
    def test_bearer_prefix(self):
        """前端标准形式：Bearer <token>"""
        assert _extract_refresh_token("Bearer abc.def.ghi") == "abc.def.ghi"

    def test_missing_header(self):
        """头缺失：原实现在这里抛 AttributeError → 500"""
        assert _extract_refresh_token(None) is None

    def test_empty_header(self):
        assert _extract_refresh_token("") is None
        assert _extract_refresh_token("   ") is None

    def test_no_space(self):
        """头无空格：原实现在这里抛 IndexError → 500；
        现按裸 token 返回，后续 verify_refresh_token 校验失败 → 401"""
        assert _extract_refresh_token("Bearer") == "Bearer"

    def test_scheme_only_with_trailing_space(self):
        """"Bearer " 去首尾空格后等同 "Bearer"（无空格），按裸 token 返回，
        后续 verify_refresh_token 校验失败 → 401，不会 500"""
        assert _extract_refresh_token("Bearer ") == "Bearer"

    def test_bare_token(self):
        """兼容裸 token（无 scheme）"""
        assert _extract_refresh_token("abc.def.ghi") == "abc.def.ghi"

    def test_other_scheme(self):
        assert _extract_refresh_token("Token abc") == "abc"


def _fake_request(token: str) -> Request:
    """构造带 Authorization 头的最小 Request 对象。"""
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/core/auth/refresh_token",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
        "query_string": b"",
        "client": ("172.17.0.1", 50000),
    }
    return Request(scope)


def _fake_user(user_id: str = "u1"):
    return type(
        "User",
        (),
        {
            "id": user_id,
            "username": "tester",
            "role_id": None,
            "is_superuser": True,
            "is_active": True,
            "user_status": 1,
        },
    )()


def _make_refresh_token() -> str:
    return create_refresh_token(
        {"sub": "u1", "username": "tester", "role_id": None, "is_superuser": True}
    )


def _patch_refresh_env(monkeypatch, stored_token):
    """替换 RedisClient.get_client 与 UserService.get_by_id。"""
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(return_value=stored_token)
    redis_mock.expire = AsyncMock()

    async def fake_get_client():
        return redis_mock

    async def fake_get_user(db, user_id):
        return _fake_user(user_id)

    monkeypatch.setattr("core.auth.api.RedisClient.get_client", fake_get_client)
    monkeypatch.setattr("core.auth.api.UserService.get_by_id", fake_get_user)
    return redis_mock


class TestRefreshTokenNoRotation:
    """刷新接口不应轮换 refresh token（多标签页/远程弹窗互踢问题）。"""

    async def test_refresh_keeps_same_refresh_token(self, monkeypatch):
        token = _make_refresh_token()
        redis_mock = _patch_refresh_env(monkeypatch, token)
        db = AsyncMock()

        resp = await refresh_token(_fake_request(token), db)

        # 返回的refresh token必须与请求携带的一致（不轮换）
        assert resp.refreshToken == token
        # access token正常签发且归属同一用户
        assert resp.accessToken != token
        payload = verify_access_token(resp.accessToken)
        assert payload is not None
        assert payload["sub"] == "u1"
        # 不覆盖Redis记录，仅滑动续期7天
        redis_mock.set.assert_not_awaited()
        redis_mock.expire.assert_awaited_once_with(
            f"{REFRESH_TOKEN_PREFIX}u1",
            int(timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS).total_seconds()),
        )

    async def test_refresh_still_rejected_after_logout(self, monkeypatch):
        """登出（Redis记录被删/不匹配）后旧refresh token仍被拒绝。"""
        token = _make_refresh_token()
        redis_mock = _patch_refresh_env(monkeypatch, "some-other-token")
        db = AsyncMock()

        with pytest.raises(HTTPException) as exc_info:
            await refresh_token(_fake_request(token), db)

        assert exc_info.value.status_code == 401
        redis_mock.expire.assert_not_awaited()
