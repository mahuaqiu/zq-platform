#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-03-25
@File: schema.py
@Desc: EnvMachine Schema - 执行机管理数据验证模式
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class EnvRegisterRequest(BaseModel):
    """执行机注册请求 Schema"""
    ip: str = Field(..., description="机器IP")
    port: str = Field(..., description="机器端口")
    namespace: str = Field(..., description="机器分类")
    version: Optional[str] = Field(None, description="机器版本")
    config_version: Optional[str] = Field(None, description="配置版本")
    devices: Dict[str, List[Any]] = Field(..., description="设备列表，key为device_type，value为device_sn列表（字符串或{\"udid\":\"...\"}对象）")
    device_versions: Optional[Dict[str, Any]] = Field(
        None,
        description="设备系统版本号：宿主机平台(windows/web/mac)为版本字符串，移动/鸿蒙平台为{设备SN: 版本号}"
    )
    scripts: Optional[Dict[str, str]] = Field(
        None,
        description="脚本版本字典，key为脚本名，value为版本号"
    )


class EnvMachineListRequest(BaseModel):
    """执行机列表查询请求 Schema"""
    namespace: Optional[str] = Field(None, description="机器分类，None表示查询全部")
    device_type: Optional[str] = Field(None, description="机器类型")
    ip: Optional[str] = Field(None, description="IP地址（模糊查询）")
    asset_number: Optional[str] = Field(None, description="资产编号（模糊查询）")
    mark: Optional[str] = Field(None, description="标签（模糊查询）")
    available: Optional[bool] = Field(None, description="是否启用")
    note: Optional[str] = Field(None, description="备注（模糊查询）")
    extra_message: Optional[str] = Field(None, description="扩展信息（模糊查询，可搜索手机号、用户名等值，支持中文）")
    page: int = Field(default=1, ge=1, description="页码")
    page_size: int = Field(default=20, ge=1, le=100, description="每页数量")


class EnvMachineCreateRequest(BaseModel):
    """新增执行机请求 Schema"""
    namespace: str = Field(..., description="机器分类")
    device_type: str = Field(..., description="机器类型：windows/mac/ios/android/harmony_mobile/harmony_pc/linux")
    asset_number: Optional[str] = Field(None, description="资产编号（Linux 可选）")
    ip: Optional[str] = Field(None, description="IP地址（Windows/Mac/Linux）")
    device_sn: Optional[str] = Field(None, description="设备SN/UDID（移动设备和鸿蒙设备）")
    note: Optional[str] = Field(None, description="备注")
    is_virtual: bool = Field(default=True, description="是否为虚拟设备")  # 新增，默认为虚拟设备
    extra_message: Optional[Dict[str, Any]] = Field(None, description="扩展信息（Linux 设备存储 SSH 认证）")


class EnvMachineUpdateRequest(BaseModel):
    """更新执行机请求 Schema"""
    asset_number: Optional[str] = Field(None, description="资产编号")
    ip: Optional[str] = Field(None, description="IP地址")
    device_sn: Optional[str] = Field(None, description="设备SN")
    mark: Optional[str] = Field(None, description="标签")
    available: Optional[bool] = Field(None, description="是否启用")
    note: Optional[str] = Field(None, description="备注")
    extra_message: Optional[Dict[str, Any]] = Field(None, description="扩展信息(JSON格式，包含机器使用的账号信息)")


class EnvMachineAllocation(BaseModel):
    """执行机申请请求 Schema"""
    id: str = Field(..., description="机器ID")
    ip: str = Field(..., description="机器IP")
    port: str = Field(..., description="机器端口")
    device_type: str = Field(..., description="机器类型")
    device_sn: Optional[str] = Field(None, description="设备SN")

    model_config = ConfigDict(extra="allow")


class EnvMachineIdItem(BaseModel):
    """执行机ID请求 Schema"""
    id: str = Field(..., description="机器ID")


class EnvSuccessResponse(BaseModel):
    """成功响应 Schema"""
    status: str = Field(default="success", description="响应状态")
    data: Any = Field(default=None, description="响应数据")


class EnvFailResponse(BaseModel):
    """失败响应 Schema"""
    status: str = Field(default="fail", description="响应状态")
    result: str = Field(..., description="错误描述")


class EnvMachineResponse(BaseModel):
    """执行机信息响应 Schema"""
    id: str = Field(..., description="机器ID")
    namespace: str = Field(..., description="机器分类")
    ip: str = Field(..., description="机器IP")
    port: Optional[str] = Field(None, description="机器端口（虚拟设备可为空）")
    asset_number: Optional[str] = Field(None, description="资产编号")
    mark: Optional[str] = Field(None, description="机器标签")
    device_type: str = Field(..., description="机器类型")
    device_sn: Optional[str] = Field(None, description="设备SN")
    available: bool = Field(..., description="是否启用")
    status: str = Field(..., description="状态")
    status_display: Optional[str] = Field(None, description="状态显示名称")
    host_upgrading: bool = Field(
        default=False,
        description="同IP的宿主机(windows/mac)是否升级中（仅移动/鸿蒙设备可能为 True）",
    )
    note: Optional[str] = Field(None, description="备注")
    sync_time: Optional[datetime] = Field(None, description="同步时间")
    extra_message: Optional[Dict[str, Any]] = Field(None, description="扩展信息")
    version: Optional[str] = Field(None, description="机器版本")
    device_version: Optional[str] = Field(None, description="设备系统版本")
    config_version: Optional[str] = Field(None, description="配置版本")
    config_status: Optional[str] = Field(None, description="配置状态")
    scripts: Optional[Dict[str, str]] = Field(None, description="脚本版本字典")
    last_keepusing_time: Optional[datetime] = Field(None, description="最后保持使用时间")
    sort: int = Field(default=0, description="排序")
    is_deleted: bool = Field(default=False, description="是否删除")
    sys_create_datetime: Optional[datetime] = Field(None, description="创建时间")
    sys_update_datetime: Optional[datetime] = Field(None, description="更新时间")
    is_virtual: bool = Field(default=False, description="是否为虚拟设备")

    model_config = ConfigDict(from_attributes=True)


class DebugActionRequest(BaseModel):
    """设备调试操作请求 Schema"""
    action_type: str = Field(..., description="操作类型：click/double_click/swipe/input/paste/press/screenshot/unlock_screen/release_session")
    params: Dict[str, Any] = Field(default_factory=dict, description="操作参数")
    screen_index: Optional[int] = Field(default=0, description="屏幕索引，0=主屏幕，1+=副屏幕")


class DebugActionResponse(BaseModel):
    """设备调试操作响应 Schema"""
    success: bool = Field(..., description="操作是否成功")
    result: Optional[Dict[str, Any]] = Field(None, description="操作结果，如截图返回 screenshot_base64")


class EnvMachineBatchDeleteRequest(BaseModel):
    """批量删除请求 Schema"""
    ids: List[str] = Field(..., description="设备 ID 列表")


class EnvMachineBatchImportResponse(BaseModel):
    """批量导入响应 Schema"""
    success_count: int = Field(..., description="成功导入数量")
    failed_items: List[Dict[str, Any]] = Field(default_factory=list, description="失败列表")


class EnvMachineBatchCommandRequest(BaseModel):
    """批量执行命令请求 Schema"""
    ids: List[str] = Field(..., description="设备 ID 列表")
    command: str = Field(..., description="命令内容")


class CommandResultItem(BaseModel):
    """单台设备执行结果 Schema"""
    id: str = Field(..., description="设备 ID")
    ip: str = Field(default="", description="设备 IP")
    device_type: str = Field(..., description="设备类型")
    device_name: str = Field(..., description="设备名称（asset_number 或 ip）")
    success: bool = Field(..., description="执行状态")
    stdout: str = Field(default="", description="标准输出")
    stderr: str = Field(default="", description="错误输出")
    duration_seconds: float = Field(default=0.0, description="执行耗时（秒）")


class EnvMachineBatchCommandResponse(BaseModel):
    """批量执行命令响应 Schema"""
    results: List[CommandResultItem] = Field(default_factory=list, description="执行结果列表")
    total: int = Field(..., description="总设备数")
    success_count: int = Field(default=0, description="成功数")
    failed_count: int = Field(default=0, description="失败数")


class BatchEnableRequest(BaseModel):
    """批量启用请求 Schema"""
    ids: List[str] = Field(..., description="设备 ID 列表")


class BatchDisableRequest(BaseModel):
    """批量停用请求 Schema"""
    ids: List[str] = Field(..., description="设备 ID 列表")


class SkippedItem(BaseModel):
    """批量启用时跳过的设备"""
    id: str = Field(..., description="设备 ID")
    ip: str = Field(default="", description="设备 IP")
    reason: str = Field(..., description="跳过原因")


class FailedItem(BaseModel):
    """批量停用时失败的设备"""
    id: str = Field(..., description="设备 ID")
    ip: str = Field(default="", description="设备 IP")


class BatchEnableResponse(BaseModel):
    """批量启用响应 Schema"""
    success_count: int = Field(..., description="成功启用数量")
    skipped_count: int = Field(default=0, description="跳过数量")
    skipped_items: List[SkippedItem] = Field(default_factory=list, description="跳过设备列表")


class BatchDisableResponse(BaseModel):
    """批量停用响应 Schema"""
    success_count: int = Field(..., description="成功停用数量")
    failed_count: int = Field(default=0, description="失败数量")
    failed_items: List[FailedItem] = Field(default_factory=list, description="失败设备列表")
