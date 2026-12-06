#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-05
@File: test_config_template_deploy_by_ip.py
@Desc: 配置下发按 IP 指定目标机器的单测
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from core.config_template.api import deploy_config
from core.config_template.deploy_service import (
    CommandDeployService,
    resolve_deploy_machine_ids,
)
from core.config_template.schema import DeployRequest
from core.config_template.service import ConfigTemplateService


def _machine(mid, ip, device_type="windows"):
    """构造一个 EnvMachine mock 对象"""
    m = MagicMock()
    m.id = mid
    m.ip = ip
    m.device_type = device_type
    return m


def _db_returning(machines):
    """构造一个查询返回指定机器列表的 db mock"""
    db = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = machines
    db.execute = AsyncMock(return_value=mock_result)
    return db


class TestDeployRequest:
    """machine_ids / machine_ips 二选一或混用"""

    def test_accepts_machine_ips_only(self):
        """只传 IP 时合法，machine_ids 为 None"""
        data = DeployRequest(template_id="tpl-1", machine_ips=["192.168.0.99"])
        assert data.machine_ips == ["192.168.0.99"]
        assert data.machine_ids is None

    def test_accepts_machine_ids_only(self):
        """只传 ID 时合法（页面下发的原有调用方式不受影响）"""
        data = DeployRequest(template_id="tpl-1", machine_ids=["m-1"])
        assert data.machine_ids == ["m-1"]
        assert data.machine_ips is None

    def test_rejects_when_no_target(self):
        """两种都没传时校验失败"""
        with pytest.raises(ValidationError):
            DeployRequest(template_id="tpl-1")

    def test_rejects_when_targets_empty(self):
        """传了空列表等同于没传"""
        with pytest.raises(ValidationError):
            DeployRequest(template_id="tpl-1", machine_ids=[], machine_ips=[])


class TestResolveDeployMachineIds:
    """machine_ids 与 machine_ips 统一解析为机器 ID"""

    async def test_resolves_ips_in_request_order(self):
        """按请求中的 IP 顺序返回机器 ID，与数据库返回顺序无关"""
        db = _db_returning([_machine("m-2", "10.0.0.2"), _machine("m-1", "192.168.0.99")])

        data = DeployRequest(template_id="tpl-1", machine_ips=["192.168.0.99", "10.0.0.2"])
        assert await resolve_deploy_machine_ids(db, data) == ["m-1", "m-2"]

    async def test_merges_ids_and_ips_without_duplicates(self):
        """ID 与 IP 混用时合并去重，保持请求顺序"""
        db = _db_returning([_machine("m-2", "10.0.0.2")])

        data = DeployRequest(
            template_id="tpl-1",
            machine_ids=["m-2", "m-3"],
            machine_ips=["10.0.0.2"],
        )
        assert await resolve_deploy_machine_ids(db, data) == ["m-2", "m-3"]

    async def test_passes_ids_through_without_query(self):
        """只传 ID 时不查库"""
        db = MagicMock()
        db.execute = AsyncMock()

        data = DeployRequest(template_id="tpl-1", machine_ids=["m-1"])
        assert await resolve_deploy_machine_ids(db, data) == ["m-1"]
        db.execute.assert_not_called()

    async def test_unknown_ip_raises_with_ip_listed(self):
        """有 IP 未匹配到执行机时抛错，并在消息里带回该 IP"""
        db = _db_returning([_machine("m-1", "192.168.0.99")])

        data = DeployRequest(template_id="tpl-1", machine_ips=["192.168.0.99", "10.0.0.2"])
        with pytest.raises(ValueError, match="10.0.0.2"):
            await resolve_deploy_machine_ids(db, data)

    async def test_filters_to_host_machine_types_in_query(self):
        """同一 IP 下挂的移动设备不应被解析：查询条件限定 windows/mac"""
        db = _db_returning([_machine("m-1", "192.168.0.99")])

        data = DeployRequest(template_id="tpl-1", machine_ips=["192.168.0.99"])
        await resolve_deploy_machine_ids(db, data)

        stmt = str(db.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "env_machine.ip IN ('192.168.0.99')" in stmt
        assert "env_machine.device_type IN ('mac', 'windows')" in stmt
        assert "env_machine.is_virtual IS false" in stmt
        assert "env_machine.is_deleted = false" in stmt


class TestDeployEndpointWiring:
    """deploy 接口把 machine_ips 解析成机器 ID 后再交给下发服务"""

    def _command_template(self):
        template = MagicMock()
        template.type = "command"
        return template

    async def test_command_deploy_receives_resolved_machine_ids(self):
        db = _db_returning([_machine("m-1", "192.168.0.99")])
        template = self._command_template()
        data = DeployRequest(template_id="tpl-1", machine_ips=["192.168.0.99"])

        with (
            patch.object(ConfigTemplateService, "get_by_id", AsyncMock(return_value=template)),
            patch.object(
                CommandDeployService, "execute_command_deploy", AsyncMock(return_value="resp")
            ) as deploy,
        ):
            assert await deploy_config(data, db) == "resp"

        deploy.assert_awaited_once_with(db, template, ["m-1"], None, None)

    async def test_config_deploy_receives_resolved_machine_ids(self):
        db = _db_returning([_machine("m-1", "192.168.0.99")])
        template = MagicMock()
        template.type = "config"
        data = DeployRequest(template_id="tpl-1", machine_ips=["192.168.0.99"])

        response = MagicMock(success_count=1, failed_count=0)
        with (
            patch.object(ConfigTemplateService, "get_by_id", AsyncMock(return_value=template)),
            patch.object(
                ConfigTemplateService, "deploy_config", AsyncMock(return_value=response)
            ) as deploy,
        ):
            assert await deploy_config(data, db) is response

        deploy.assert_awaited_once_with(db, template_id="tpl-1", machine_ids=["m-1"])

    async def test_unknown_ip_is_reported_as_404_with_ip(self):
        """IP 匹配不到执行机时接口返回 404，detail 带回未匹配的 IP"""
        db = _db_returning([])
        data = DeployRequest(template_id="tpl-1", machine_ips=["10.0.0.2"])

        with patch.object(
            ConfigTemplateService, "get_by_id", AsyncMock(return_value=self._command_template())
        ):
            with pytest.raises(HTTPException) as exc_info:
                await deploy_config(data, db)

        assert exc_info.value.status_code == 404
        assert "10.0.0.2" in exc_info.value.detail
