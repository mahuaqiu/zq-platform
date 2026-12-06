#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Core模块统一路由入口
"""
from fastapi import APIRouter

from core.auth.api import router as auth_router
from core.dept.api import router as dept_router
from core.menu.api import router as menu_router
from core.permission.api import router as permission_router
from core.role.api import router as role_router
from core.user.api import router as user_router
from core.login_log.api import router as login_log_router
from core.oauth.api import router as oauth_router
from core.feature_analysis.api import router as feature_analysis_router
from core.issues_analysis.api import router as issues_analysis_router
from core.env_machine.api import router as env_machine_router
from core.test_report.api import router as test_report_router
from core.scheduler.api import router as scheduler_router
from core.config_template.api import router as config_template_router
from core.config_template.api import IP_TEMPLATE_ROUTER
from core.config_template.api import TASK_ROUTER
from core.config_center.api import router as config_center_router
from core.performance_monitor.api import router as performance_monitor_router
from core.scenario.api import router as scenario_router

router = APIRouter()

# 注册子模块路由
router.include_router(auth_router)
router.include_router(dept_router)
router.include_router(menu_router)
router.include_router(permission_router)
router.include_router(role_router)
router.include_router(user_router)
router.include_router(login_log_router)
router.include_router(oauth_router)
router.include_router(feature_analysis_router)
router.include_router(issues_analysis_router)
router.include_router(env_machine_router)
router.include_router(test_report_router)
router.include_router(scheduler_router)
router.include_router(config_template_router)
router.include_router(IP_TEMPLATE_ROUTER)
router.include_router(TASK_ROUTER)
router.include_router(config_center_router)
router.include_router(performance_monitor_router)
router.include_router(scenario_router)
