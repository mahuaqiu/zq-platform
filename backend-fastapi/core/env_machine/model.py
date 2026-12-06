#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-03-25
@File: model.py
@Desc: EnvMachine Model - 执行机模型 - 用于管理自动化测试执行机
"""
from datetime import datetime

from sqlalchemy import Column, String, Boolean, Text, DateTime, JSON, Index, text

from app.base_model import BaseModel


class EnvMachine(BaseModel):
    """
    执行机表

    字段说明：
    - namespace: 机器分类
    - ip: 机器 IP（支持 IPv6）
    - port: 机器端口
    - mark: 机器标签，多个用逗号分隔
    - device_type: 机器类型：windows/mac/android/ios
    - device_sn: 设备 SN（移动端必填）
    - available: 是否启用
    - status: 状态：online/using/offline
    - note: 备注
    - sync_time: 同步时间
    - extra_message: 扩展信息，按标签存储
    - version: 机器版本（Worker 软件版本）
    - device_version: 设备系统版本，Worker 启动时查询一次后随注册上报
    - last_keepusing_time: 最后保持使用时间
    """
    __tablename__ = "env_machine"

    # 机器分类
    namespace = Column(String(64), nullable=False, comment="机器分类")

    # 机器 IP（支持 IPv6）
    ip = Column(String(45), nullable=False, comment="机器 IP")

    # 机器端口（虚拟设备可为空）
    port = Column(String(10), nullable=True, comment="机器端口")

    # 资产编号
    asset_number = Column(String(32), nullable=True, comment="资产编号")

    # 机器标签，多个用逗号分隔
    mark = Column(String(255), nullable=True, comment="机器标签")

    # 机器类型：windows/mac/android/ios
    device_type = Column(String(20), nullable=False, comment="机器类型")

    # 设备 SN（移动端必填）
    device_sn = Column(String(64), nullable=True, comment="设备 SN")

    # 是否启用
    available = Column(Boolean, nullable=False, default=False, comment="是否启用")

    # 是否为虚拟设备（虚拟设备不参与离线检测和重启重载）
    is_virtual = Column(Boolean, nullable=False, default=False, comment="是否为虚拟设备")

    # 状态：online/using/offline
    status = Column(String(20), nullable=False, default="online", comment="状态")

    # 备注
    note = Column(Text, nullable=True, comment="备注")

    # 同步时间
    sync_time = Column(DateTime, nullable=False, default=datetime.now, comment="同步时间")

    # 扩展信息，按标签存储
    extra_message = Column(JSON, nullable=True, comment="扩展信息")

    # 机器版本
    version = Column(String(32), nullable=True, comment="机器版本")

    # 设备系统版本（如 Windows 10.0.26100.9711、鸿蒙 HAD-W24 7.0.0.111）
    device_version = Column(String(64), nullable=True, comment="设备系统版本")

    # 配置版本
    config_version = Column(String(20), nullable=True, comment="配置版本")

    # 配置下发状态
    config_status = Column(String(20), nullable=True, default=None, comment="配置状态: updating/null")

    # 脚本版本字典（JSON 格式）
    scripts = Column(JSON, nullable=True, comment="脚本版本字典")

    # 最后保持使用时间
    last_keepusing_time = Column(DateTime, nullable=True, comment="最后保持使用时间")

    # Worker 物理身份唯一；虚拟设备不受该约束。
    __table_args__ = (
        Index(
            "uq_env_machine_active_host_identity",
            "ip",
            "device_type",
            unique=True,
            postgresql_where=text(
                "is_deleted = false AND is_virtual = false AND device_sn IS NULL"
            ),
        ),
        Index(
            "uq_env_machine_active_device_identity",
            "ip",
            "device_type",
            "device_sn",
            unique=True,
            postgresql_where=text(
                "is_deleted = false AND is_virtual = false AND device_sn IS NOT NULL"
            ),
        ),
        Index("ix_env_machine_status", "status"),
        Index("ix_env_machine_sync_time", "sync_time"),
        Index("ix_env_machine_is_virtual", "is_virtual"),  # 新增
    )

    # 状态显示名称映射
    STATUS_DISPLAY = {
        "online": "在线",
        "using": "使用中",
        "offline": "离线",
        "upgrading": "升级中",
        "config_updating": "配置更新中",
    }

    def get_status_display(self) -> str:
        """返回状态的中文显示名称"""
        return self.STATUS_DISPLAY.get(self.status, self.status)

    def to_cache_dict(self) -> dict:
        """转换为缓存字典格式"""
        return {
            "id": self.id,
            "namespace": self.namespace,
            "ip": self.ip,
            "port": self.port,
            "asset_number": self.asset_number,
            "mark": self.mark,
            "device_type": self.device_type,
            "device_sn": self.device_sn,
            "available": self.available,
            "is_virtual": self.is_virtual,  # 新增
            "status": self.status,
            "note": self.note,
            "sync_time": self.sync_time.isoformat() if self.sync_time else None,
            "extra_message": self.extra_message,
            "version": self.version,
            "config_version": self.config_version,
            "config_status": self.config_status,
            "scripts": self.scripts,
            "last_keepusing_time": self.last_keepusing_time.isoformat() if self.last_keepusing_time else None,
        }

    def __str__(self):
        return f"{self.namespace}/{self.ip}:{self.port} ({self.device_type})"
