#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-05
@File: test_config_template_deploy_error_passthrough.py
@Desc: 配置下发接口错误透传单测
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from core.config_template.api import deploy_config
from core.config_template.deploy_service import CommandDeployService
from core.config_template.schema import DeployRequest
from core.config_template.service import ConfigTemplateService


async def test_http_exception_from_command_deploy_keeps_its_status_and_detail():
    """下发服务抛出的 HTTPException（如 400 没有可执行的机器）应原样返回，不能被兜底改成 500"""
    template = MagicMock()
    template.type = "command"
    data = DeployRequest(template_id="tpl-1", machine_ids=["m-1"])

    with (
        patch.object(ConfigTemplateService, "get_by_id", AsyncMock(return_value=template)),
        patch.object(
            CommandDeployService,
            "execute_command_deploy",
            AsyncMock(side_effect=HTTPException(status_code=400, detail="没有可执行的机器")),
        ),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await deploy_config(data, MagicMock())

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "没有可执行的机器"
