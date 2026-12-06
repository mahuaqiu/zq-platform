#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-04-15
@File: schema.py
@Desc: ConfigTemplate Schema - 配置模板数据验证模式
"""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, ValidationInfo


class ConfigTemplateCreate(BaseModel):
    """创建配置模板请求 Schema"""
    name: str = Field(..., max_length=64, description="模板名称")
    type: str = Field(default="config", description="模板类型: config/script/command")
    script_name: Optional[str] = Field(None, max_length=128, description="脚本名称")
    command: Optional[str] = Field(None, description="命令内容（仅command类型）")
    command_timeout: int = Field(120, ge=1, le=3600, description="命令超时时间(秒)，仅command类型")
    namespace: Optional[str] = Field(None, max_length=64, description="命名空间")
    note: Optional[str] = Field(None, description="备注")
    config_content: str = Field(..., description="配置内容")

    @field_validator('type')
    @classmethod
    def validate_type(cls, v: str) -> str:
        if v not in ('config', 'script', 'command'):
            raise ValueError('模板类型必须是 config、script 或 command')
        return v

    @field_validator('script_name')
    @classmethod
    def validate_script_name(cls, v: Optional[str], info: ValidationInfo) -> Optional[str]:
        # 脚本类型时 script_name 必填
        if info.data.get('type') == 'script' and not v:
            raise ValueError('脚本类型必须填写脚本名称')
        # 校验扩展名
        if v:
            ext = v.lower().split('.')[-1] if '.' in v else ''
            if ext not in ('ps1', 'bat', 'sh'):
                raise ValueError('脚本扩展名必须是 .ps1, .bat 或 .sh')
        return v

    @field_validator('command')
    @classmethod
    def validate_command(cls, v: Optional[str], info: ValidationInfo) -> Optional[str]:
        # command 类型时 command 必填
        if info.data.get('type') == 'command' and not v:
            raise ValueError('运行命令类型必须填写命令内容')
        return v


class ConfigTemplateUpdate(BaseModel):
    """更新配置模板请求 Schema"""
    name: Optional[str] = Field(None, max_length=64, description="模板名称")
    type: Optional[str] = Field(None, description="模板类型")
    script_name: Optional[str] = Field(None, max_length=128, description="脚本名称")
    command: Optional[str] = Field(None, description="命令内容")
    command_timeout: Optional[int] = Field(None, ge=1, le=3600, description="命令超时时间(秒)")
    namespace: Optional[str] = Field(None, max_length=64, description="命名空间")
    note: Optional[str] = Field(None, description="备注")
    config_content: Optional[str] = Field(None, description="配置内容")

    @field_validator('type')
    @classmethod
    def validate_type(cls, v: Optional[str]) -> Optional[str]:
        if v and v not in ('config', 'script', 'command'):
            raise ValueError('模板类型必须是 config、script 或 command')
        return v


class ConfigTemplateResponse(BaseModel):
    """配置模板响应 Schema"""
    id: str = Field(..., description="模板ID")
    name: str = Field(..., description="模板名称")
    type: str = Field(..., description="模板类型")
    script_name: Optional[str] = Field(None, description="脚本名称")
    command: Optional[str] = Field(None, description="命令内容")
    command_timeout: int = Field(120, description="命令超时时间(秒)")
    namespace: Optional[str] = Field(None, description="命名空间")
    note: Optional[str] = Field(None, description="备注")
    config_content: str = Field(..., description="配置内容")
    version: str = Field(..., description="版本号")
    sys_create_datetime: Optional[datetime] = Field(None, description="创建时间")
    sys_update_datetime: Optional[datetime] = Field(None, description="更新时间")

    model_config = ConfigDict(from_attributes=True)


class DeployRequest(BaseModel):
    """下发配置请求 Schema"""
    template_id: str = Field(..., description="模板ID")
    machine_ids: Optional[List[str]] = Field(None, description="机器ID列表")
    machine_ips: Optional[List[str]] = Field(None, description="机器IP列表（由平台解析为执行机）")
    # command 类型时支持覆盖命令内容
    command: Optional[str] = Field(None, description="命令内容（仅command类型使用，可选覆盖）")
    # command 类型时支持覆盖命令超时时间(秒)
    timeout: Optional[int] = Field(
        None, ge=1, le=3600, description="命令超时时间(秒)，覆盖模板设置"
    )

    @model_validator(mode="after")
    def validate_machine_targets(self) -> "DeployRequest":
        # machine_ids 与 machine_ips 至少提供一个，可混用
        if not self.machine_ids and not self.machine_ips:
            raise ValueError("machine_ids 与 machine_ips 至少提供一个")
        return self


class DeployDetail(BaseModel):
    """下发详情 Schema"""
    machine_id: str = Field(..., description="机器ID")
    ip: str = Field(..., description="机器IP")
    status: str = Field(..., description="下发状态: success/failed/skipped")
    error_message: Optional[str] = Field(None, description="错误信息")
    skip_reason: Optional[str] = Field(None, description="跳过原因")


class DeployResponse(BaseModel):
    """下发配置响应 Schema"""
    task_id: Optional[str] = Field(None, description="任务ID（command类型异步执行时返回）")
    success_count: int = Field(0, description="成功数量")
    failed_count: int = Field(0, description="失败数量")
    skipped_count: int = Field(0, description="跳过数量")
    details: List[DeployDetail] = Field(default_factory=list, description="下发详情列表")


class ConfigPreviewMachine(BaseModel):
    """配置预览机器 Schema"""
    id: str = Field(..., description="机器ID")
    ip: str = Field(..., description="机器IP")
    namespace: str = Field(..., description="命名空间")
    device_type: str = Field(..., description="设备类型")
    status: str = Field(..., description="设备状态")
    config_status: str = Field(..., description="配置状态: synced/pending/updating/offline")
    config_version: Optional[str] = Field(None, description="配置版本")
    scripts: Optional[dict] = Field(None, description="脚本版本字典")


class ConfigPreviewResponse(BaseModel):
    """配置预览响应 Schema"""
    template_version: str = Field(..., description="模板版本")
    deployable_count: int = Field(..., description="可下发数量")
    updating_count: int = Field(..., description="更新中数量")
    offline_count: int = Field(..., description="离线数量")
    machines: List[ConfigPreviewMachine] = Field(..., description="机器列表")


# ========== IP 模板 Schema ==========

class MachineSelectionTemplateStatsResponse(BaseModel):
    """IP 模板机器统计响应 Schema"""
    total: int = Field(0, description="模板 machine_ids 总数")
    available: int = Field(0, description="在 EnvMachine 中且未删除且非虚拟的数量")
    online: int = Field(0, description="available 中 status=online 的数量")
    using: int = Field(0, description="available 中 status=using（使用中）的数量")
    offline: int = Field(0, description="available 中其余状态（离线等）的数量")
    lost: int = Field(0, description="machine_ids 中已不在 EnvMachine（已删除）的数量")


class MachineDetailResponse(BaseModel):
    """IP 模板内单台机器明细响应 Schema"""
    id: str = Field(..., description="机器ID（模板保存的原始ID）")
    ip: Optional[str] = Field(None, description="机器IP，已删除时为 null")
    device_type: Optional[str] = Field(None, description="设备类型，已删除时为 null")
    status: Optional[str] = Field(None, description="机器状态 online/using/offline，已删除时为 null")
    exists: bool = Field(True, description="是否在 EnvMachine 中存在（未删除且非虚拟）")


class MachineSelectionTemplateDetailResponse(BaseModel):
    """IP 模板机器明细响应 Schema"""
    template_id: str = Field(..., description="模板ID")
    machines: List[MachineDetailResponse] = Field(default_factory=list, description="机器明细列表")


class MachineSelectionTemplateCreate(BaseModel):
    """创建机器选择模板请求 Schema"""
    name: str = Field(..., max_length=64, description="模板名称")
    namespace: Optional[str] = Field(None, max_length=64, description="命名空间筛选")
    device_type: Optional[str] = Field(None, max_length=20, description="设备类型筛选")
    ip_pattern: Optional[str] = Field(None, max_length=64, description="IP模糊匹配")
    machine_ids: Optional[List[str]] = Field(None, description="固定机器ID列表")
    machine_targets: Optional[List[dict]] = Field(None, description="机器目标快照（IP + 设备类型 + SN）")
    note: Optional[str] = Field(None, description="备注")


class MachineSelectionTemplateUpdate(BaseModel):
    """更新机器选择模板请求 Schema"""
    name: Optional[str] = Field(None, max_length=64, description="模板名称")
    namespace: Optional[str] = Field(None, max_length=64, description="命名空间筛选")
    device_type: Optional[str] = Field(None, max_length=20, description="设备类型筛选")
    ip_pattern: Optional[str] = Field(None, max_length=64, description="IP模糊匹配")
    machine_ids: Optional[List[str]] = Field(None, description="固定机器ID列表")
    machine_targets: Optional[List[dict]] = Field(None, description="机器目标快照（IP + 设备类型 + SN）")
    note: Optional[str] = Field(None, description="备注")


class MachineSelectionTemplateResponse(BaseModel):
    """机器选择模板响应 Schema"""
    id: str = Field(..., description="模板ID")
    name: str = Field(..., description="模板名称")
    namespace: Optional[str] = Field(None, description="命名空间筛选")
    device_type: Optional[str] = Field(None, description="设备类型筛选")
    ip_pattern: Optional[str] = Field(None, description="IP模糊匹配")
    machine_ids: Optional[List[str]] = Field(None, description="固定机器ID列表")
    machine_targets: Optional[List[dict]] = Field(None, description="机器目标快照（IP + 设备类型 + SN）")
    note: Optional[str] = Field(None, description="备注")
    resolved_stats: MachineSelectionTemplateStatsResponse = Field(
        default_factory=MachineSelectionTemplateStatsResponse,
        description="模板机器统计（批量解析后回填）"
    )
    version: str = Field(..., description="版本号")
    sys_create_datetime: Optional[datetime] = Field(None, description="创建时间")
    sys_update_datetime: Optional[datetime] = Field(None, description="更新时间")

    model_config = ConfigDict(from_attributes=True)


# ========== 命令任务 Schema ==========

class CommandTaskResponse(BaseModel):
    """命令任务响应 Schema"""
    id: str = Field(..., description="任务ID")
    template_id: Optional[str] = Field(None, description="关联模板ID")
    template_type: str = Field(..., description="模板类型: config/script/command")
    template_name: str = Field(..., description="模板名称")
    command: Optional[str] = Field(None, description="命令内容")
    command_timeout: int = Field(120, description="命令超时时间(秒)")
    machine_count: int = Field(..., description="目标机器数量")
    status: str = Field(..., description="任务状态: running/success/failed/partial")
    success_count: int = Field(..., description="成功数量")
    failed_count: int = Field(..., description="失败数量")
    result_detail: Optional[List[dict]] = Field(None, description="执行结果详情")
    sys_create_datetime: Optional[datetime] = Field(None, description="创建时间")
    finished_datetime: Optional[datetime] = Field(None, description="结束时间")

    model_config = ConfigDict(from_attributes=True)


class CommandTaskDetailResponse(CommandTaskResponse):
    """命令任务详情响应 Schema（包含机器详细信息）"""
    machines: Optional[List[dict]] = Field(None, description="目标机器列表")

    model_config = ConfigDict(from_attributes=True)
