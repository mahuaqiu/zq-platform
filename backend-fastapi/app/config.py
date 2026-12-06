#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-12-31
@File: config.py
@Desc: 应用配置 - # 环境标识
"""
import json
import logging
import os
from typing import Dict, List, Literal, Optional

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """应用配置"""
    # 环境标识
    ENV: Literal["dev", "uat", "prod"] = "dev"
    DEBUG: bool = True
    
    # 应用配置
    APP_NAME: str = "FastAPI Demo"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    
    # 数据库配置
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "postgres"
    DB_PASSWORD: str = ""
    DB_NAME: str = ""
    
    # 数据库连接URL（可手动配置，否则自动拼接）
    DATABASE_URL: Optional[str] = None
    
    # 分页配置
    PAGE_SIZE: int = 20
    PAGE_MAX_SIZE: int = 100
    
    # Redis配置
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""
    REDIS_DB: int = 0
    REDIS_URL: Optional[str] = None
    
    # 缓存配置
    CACHE_DEFAULT_EXPIRE: int = 300  # 默认缓存过期时间（秒）
    CACHE_PREFIX: str = "fastapi:"  # 缓存key前缀
    
    # JWT配置
    JWT_SECRET_KEY: str = "your-secret-key-change-in-production"  # JWT密钥，生产环境必须修改
    JWT_ALGORITHM: str = "HS256"  # JWT算法
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30  # Access Token过期时间（分钟）
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7  # Refresh Token过期时间（天）

    # 测试报告外部访问地址
    TEST_REPORT_EXTERNAL_BASE_URL: str = "http://192.168.0.99:8000"
    # 任务聚合配置，JSON格式，如 {"windows_uisdk": ["windows_uisdk1", "windows_uisdk2"]}
    TASK_AGGREGATION_CONFIG: str = ""

    # Namespace 配置（JSON 格式）
    NAMESPACE_CONFIG: str = ""

    # 执行机申请权限配置（JSON格式）
    ENV_APPLY_AUTH: str = ""

    # 执行主机IP（用于定时任务IP匹配）
    HOST_IP: str = ""

    # 执行机最长连续使用时长（小时），超过后拒绝 keepusing，需先释放设备
    ENV_MACHINE_KEEPUSING_MAX_HOURS: float = 3.0

    # 测试报告 HTML 存储配置
    TEST_REPORT_HTML_PATH: str = "/data/test_reports"  # HTML 文件存储路径
    TEST_REPORT_HTML_CLEANUP_DAYS: int = 15  # HTML 文件保留天数
    TEST_REPORT_DETAIL_CLEANUP_DAYS: int = 30  # 明细记录保留天数
    TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS: int = 30  # 上传日志保留天数
    TEST_REPORT_REFRESH_DEBOUNCE_SECONDS: float = 2  # 汇总刷新队列的静默期（秒）
    TEST_REPORT_REFRESH_MAX_RETRIES: int = 5  # 汇总重算失败后的最大重试次数
    TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS: float = 10  # 读时校验：汇总落后原始数据超过多少秒就同步重算

    # 场景回放截图存储
    SCENARIO_SCREENSHOT_PATH: str = "/data/scenario_screenshots"

    # OCR 服务地址（场景编辑器截图 OCR 热区直调，协议对齐 autotest/common/ocr_client.py；
    # 留空时端点降级返回 {items: []}，前端转手输）
    OCR_SERVICE_URL: str = ""

    # OAuth配置
    GRANT_ADMIN_TO_OAUTH_USER: bool = False  # 是否给OAuth用户授予管理员权限
    # Gitee OAuth
    GITEE_CLIENT_ID: Optional[str] = None
    GITEE_CLIENT_SECRET: Optional[str] = None
    GITEE_REDIRECT_URI: Optional[str] = 'https://fastapi.zq-platform.cn/oauth/gitee/callback'
    # GitHub OAuth
    GITHUB_CLIENT_ID: Optional[str] = None
    GITHUB_CLIENT_SECRET: Optional[str] = None
    GITHUB_REDIRECT_URI: Optional[str] = 'https://fastapi.zq-platform.cn/oauth/github/callback'
    # QQ OAuth
    QQ_APP_ID: Optional[str] = None
    QQ_APP_KEY: Optional[str] = None
    QQ_REDIRECT_URI: Optional[str] = 'https://fastapi.zq-platform.cn/oauth/qq/callback'
    # Google OAuth
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_REDIRECT_URI: Optional[str] = 'https://fastapi.zq-platform.cn/oauth/google/callback'
    # 微信 OAuth
    WECHAT_APP_ID: Optional[str] = None
    WECHAT_APP_SECRET: Optional[str] = None
    WECHAT_REDIRECT_URI: Optional[str] = 'https://fastapi.zq-platform.cn/oauth/wechat/callback'
    # Microsoft OAuth
    MICROSOFT_CLIENT_ID: Optional[str] = None
    MICROSOFT_CLIENT_SECRET: Optional[str] = None
    MICROSOFT_REDIRECT_URI: Optional[str] = 'https://fastapi.zq-platform.cn/oauth/microsoft/callback'
    # 钉钉 OAuth
    DINGTALK_APP_ID: Optional[str] = None
    DINGTALK_APP_SECRET: Optional[str] = None
    DINGTALK_REDIRECT_URI: Optional[str] = 'https://localhost:5777/oauth/dingtalk/callback'
    # 飞书 OAuth
    FEISHU_APP_ID: Optional[str] = None
    FEISHU_APP_SECRET: Optional[str] = None
    FEISHU_REDIRECT_URI: Optional[str] = 'https://localhost:5777/oauth/feishu/callback'

    # CORS 配置（跨域允许的 origins，逗号分隔）
    CORS_ORIGINS: str = "*"  # 默认允许所有来源，生产环境建议限制

    model_config = SettingsConfigDict(
        env_file=f"env/{os.getenv('ENV', 'dev')}.env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )
    
    @model_validator(mode="after")
    def build_urls(self) -> "Settings":
        """自动拼接DATABASE_URL和REDIS_URL"""
        if not self.DATABASE_URL:
            self.DATABASE_URL = (
                f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASSWORD}"
                f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
            )
        if not self.REDIS_URL:
            if self.REDIS_PASSWORD:
                self.REDIS_URL = (
                    f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
                )
            else:
                self.REDIS_URL = f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return self

    @property
    def task_aggregation_map(self) -> Dict[str, List[str]]:
        """解析聚合配置"""
        if not self.TASK_AGGREGATION_CONFIG:
            return {}
        try:
            return json.loads(self.TASK_AGGREGATION_CONFIG)
        except json.JSONDecodeError as e:
            logger.warning(f"TASK_AGGREGATION_CONFIG JSON 解析失败: {e}")
            return {}

    @property
    def namespace_map(self) -> Dict[str, str]:
        """解析 namespace 配置"""
        default_config = {"meeting_gamma": "集成验证", "meeting_app": "APP", "meeting_av": "音视频", "meeting_public": "公共设备"}
        if not self.NAMESPACE_CONFIG:
            return default_config
        try:
            return json.loads(self.NAMESPACE_CONFIG)
        except json.JSONDecodeError as e:
            logger.warning(f"NAMESPACE_CONFIG JSON 解析失败: {e}, 使用默认配置")
            return default_config

    @property
    def env_apply_auth_map(self) -> Dict[str, List[str]]:
        """解析执行机申请权限配置"""
        if not self.ENV_APPLY_AUTH:
            return {}
        try:
            return json.loads(self.ENV_APPLY_AUTH)
        except json.JSONDecodeError as e:
            logger.warning(f"ENV_APPLY_AUTH JSON 解析失败: {e}")
            return {}


def get_settings() -> Settings:
    """根据环境变量加载对应的配置文件"""
    env = os.getenv("ENV", "dev")
    return Settings(_env_file=f"env/{env}.env")


settings = get_settings()
