#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-12-31
@File: auth_middleware.py
@Desc: Auth Middleware - 全局认证和鉴权中间件 - 
"""
from typing import List, Optional, Callable
import re

from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from utils.security import verify_access_token
from utils.logging_config import get_logger

logger = get_logger("auth")


# 默认白名单路由（不需要认证）
DEFAULT_WHITE_LIST = [
    # 认证相关
    "/api/core/login",
    "/api/core/refresh_token",
    # 文档相关
    "/docs",
    "/redoc",
    "/openapi.json",
    # 健康检查
    "/",
    "/health",
    # 执行机管理接口（供外部 worker 调用，无需认证）
    "/api/core/env/register",
    "/unregister",  # 执行机注销接口
]

# OAuth白名单正则模式
OAUTH_WHITE_LIST_PATTERNS = [
    r"^/api/core/oauth/.*/authorize$",   # OAuth授权URL获取
    r"^/api/core/oauth/.*/callback$",    # OAuth回调处理
]

# WebSocket白名单正则模式（WebSocket自己处理Token认证）
WEBSOCKET_WHITE_LIST_PATTERNS = [
    r"^/ws/.*",  # 所有WebSocket路径
]

# 白名单正则模式（支持通配符）
DEFAULT_WHITE_LIST_PATTERNS = [
    r"^/docs.*",
    r"^/redoc.*",
    *OAUTH_WHITE_LIST_PATTERNS,  # OAuth相关接口
    *WEBSOCKET_WHITE_LIST_PATTERNS,  # WebSocket相关接口
    # 执行机管理接口（供外部 worker 调用，无需认证）- 只放行注册和Worker升级相关
    r"^/api/core/env/register$",           # 执行机注册
    r"^/api/core/env/upgrade/worker/.*",   # Worker获取升级信息、触发升级（无需认证）
    # 公开接口（无需认证）
    r"^/env/.*",
    # AI助手公开接口（供外部系统发送消息和接收回调，无需认证）
    r"^/api/public/.*",
    # 测试报告 HTML 静态文件（公开访问）
    r"^/test-reports-html/.*",
    r"^/scenario-shots/.*",                      # 场景回放截图(与测试报告同模式公开)
    r"^/api/core/scenario/[\w-]+/steps/batch$",  # worker 录制步骤回传(与 /env/register 同策略)
    # 测试日志上报接口（供外部 worker 调用，无需认证）
    # 外部系统触发已保存脚本下发/查询进度，无需认证
    r"^/api/core/config-template/deploy-script$",
    r"^/api/core/config-template/deploy-script/[^/]+$",
    r"^/api/core/test-report/fail$",     # 推送失败用例记录
    r"^/api/core/test-report/upload$",   # 上传测试报告 HTML
    # 性能监控上报接口（供外部 worker 调用，无需认证）
    r"^/api/core/performance-monitor/report$",  # 上报性能样本
    r"^/api/core/performance-monitor/collect/worker-event$",  # 上报采集终态事件
    # 导出报告下载接口（通过任务ID验证，无需Token认证）
    r"^/api/core/performance-monitor/version/export/download/.*$",
    # 外部系统直接调用：命令/配置/脚本下发与性能采集（无需认证）
    # 注意：白名单仅按路径匹配不分方法，以下模式均为路径上方法唯一的窄匹配，
    # 刻意不放行 GET+DELETE 共路径的 /collect/{id} 与 /command-task/{id}，避免开放删除操作
    r"^/api/core/config-template/deploy$",  # 命令/配置/脚本下发
    r"^/api/core/command-task/[^/]+/status$",  # 命令任务进度查询（GET-only 独立路径）
    r"^/api/core/performance-monitor/collect/start$",  # 开始采集
    r"^/api/core/performance-monitor/collect/stop$",  # 停止采集
    r"^/api/core/performance-monitor/collect/status$",  # 查询设备采集状态
    r"^/api/core/performance-monitor/collect/[^/]+/data$",  # 采集数据（全量）
    r"^/api/core/performance-monitor/collect/[^/]+/data/range$",  # 采集数据（区间）
    r"^/api/core/performance-monitor/collect/[^/]+/latest$",  # 最新采集样本
]

# 允许使用Query参数传递Token的API路径模式（出于安全考虑，仅限特定接口）
# 主要用于文件下载、流式传输等无法设置Header的场景
QUERY_TOKEN_ALLOWED_PATTERNS = [
    r"^/api/core/file_manager/stream/.*",      # 文件流式传输
    r"^/api/core/file_manager/proxy/.*",       # 文件代理访问
    r"^/api/core/file_manager/file/download.*", # 文件下载
    r"^/api/core/env/machine/[^/]+/files/download$",  # 执行机产物文件下载(浏览器原生下载无法带 Header,?token= 鉴权)
    r"^/api/core/scenario/[\w-]+/export$",     # 场景步骤导出(浏览器原生下载无法带 Header,?token= 鉴权)
]


class AuthPermissionMiddleware(BaseHTTPMiddleware):
    """
    全局认证和鉴权中间件
    
    功能：
    - 认证：验证JWT Token的有效性
    - 鉴权：基于API路径的动态权限检查
    
    工作流程：
    1. 检查是否在白名单中，是则直接放行
    2. 验证JWT Token，获取用户信息
    3. 根据请求的API路径和方法，查找Permission表中是否有对应的权限记录
    4. 如果有权限记录，检查用户的角色是否关联了该权限
    5. 如果用户角色有该权限，则放行；否则返回403
    6. 如果Permission表中没有该API的权限记录，则默认放行
    """
    
    def __init__(
        self,
        app,
        white_list: Optional[List[str]] = None,
        white_list_patterns: Optional[List[str]] = None,
        enable_permission_check: bool = True,
    ):
        """
        初始化中间件
        
        :param app: FastAPI应用
        :param white_list: 白名单路由列表（精确匹配）
        :param white_list_patterns: 白名单正则模式列表
        :param enable_permission_check: 是否启用权限检查（默认True）
        """
        super().__init__(app)
        self.white_list = set(white_list or DEFAULT_WHITE_LIST)
        self.white_list_patterns = [
            re.compile(p) for p in (white_list_patterns or DEFAULT_WHITE_LIST_PATTERNS)
        ]
        self.enable_permission_check = enable_permission_check
    
    def is_white_listed(self, path: str) -> bool:
        """检查路径是否在白名单中"""
        if path in self.white_list:
            return True
        
        for pattern in self.white_list_patterns:
            if pattern.match(path):
                return True
        
        return False
    
    def _is_query_token_allowed(self, path: str) -> bool:
        """
        检查路径是否允许使用Query参数传递Token
        
        出于安全考虑，仅允许特定接口使用Query Token
        """
        for pattern in [re.compile(p) for p in QUERY_TOKEN_ALLOWED_PATTERNS]:
            if pattern.match(path):
                return True
        return False

    def _extract_token(self, request: Request) -> str | None:
        """
        从请求中提取Token
        
        支持两种方式：
        1. Authorization Header: Bearer <token>（所有接口）
        2. Query参数: ?token=<token>（仅限特定接口，如文件下载）
        """
        # 优先从Authorization头获取
        auth_header = request.headers.get("Authorization")
        if auth_header:
            parts = auth_header.split()
            if len(parts) == 2 and parts[0].lower() == "bearer":
                return parts[1]
        
        # Query参数方式仅限特定接口
        path = request.url.path
        if self._is_query_token_allowed(path):
            token = request.query_params.get("token")
            if token:
                return token
        
        return None
    
    async def dispatch(self, request: Request, call_next: Callable):
        """处理请求"""
        path = request.url.path
        method = request.method
        
        # 白名单路由直接放行
        if self.is_white_listed(path):
            return await call_next(request)
        
        # OPTIONS请求放行（CORS预检）
        if method == "OPTIONS":
            return await call_next(request)
        
        # ========== 认证（Authentication）==========
        token = self._extract_token(request)
        if not token:
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": "未提供认证凭据"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        payload = verify_access_token(token)
        if not payload:
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": "无效或过期的Token"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        # 将用户信息存入request.state
        user_id = payload.get("sub")
        role_id = payload.get("role_id")
        is_superuser = payload.get("is_superuser", False)
        
        request.state.user_id = user_id
        request.state.username = payload.get("username")
        request.state.role_id = role_id
        request.state.is_superuser = is_superuser
        request.state.token_payload = payload
        
        # ========== 鉴权（Authorization）==========
        if self.enable_permission_check:
            # 超级管理员跳过权限检查
            if not is_superuser:
                from app.database import AsyncSessionLocal
                from utils.permission import check_api_permission

                async with AsyncSessionLocal() as db:
                    has_permission, error_msg = await check_api_permission(
                        db=db,
                        user_id=user_id,
                        role_id=role_id,
                        is_superuser=is_superuser,
                        request_path=path,
                        http_method=method,
                    )
                    
                    if not has_permission:
                        return JSONResponse(
                            status_code=status.HTTP_403_FORBIDDEN,
                            content={"detail": error_msg or "权限不足"},
                        )
        
        return await call_next(request)


