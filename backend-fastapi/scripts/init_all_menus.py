#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
统一菜单初始化脚本
执行方式: cd backend-fastapi && python scripts/init_all_menus.py

功能：清空菜单表，重新初始化所有菜单

注意：超级管理员（is_superuser=True）自动拥有所有菜单权限，无需额外分配
"""
import asyncio
import sys
from pathlib import Path

# 添加项目根目录到 sys.path
backend_dir = Path(__file__).parent.parent
sys.path.insert(0, str(backend_dir))

from sqlalchemy import delete, text
from app.database import AsyncSessionLocal
from core.menu.model import Menu


# 所有菜单配置数据（按层级顺序排列）
ALL_MENUS = [
    # ==================== 设备管理（一级菜单）====================
    {
        "id": "env-machine-root",
        "name": "EnvMachine",
        "title": "设备管理",
        "path": "/env-machine",
        "type": "catalog",
        "icon": "ep:monitor",
        "order": 1,
        "parent_id": None,
    },
    # 设备管理子菜单
    {
        "id": "env-machine-monitor",
        "name": "EnvMachineMonitor",
        "title": "设备监控",
        "path": "/env-machine/monitor",
        "type": "menu",
        "component": "/views/device-monitor/index",
        "parent_id": "env-machine-root",
        "order": 1,
    },
    {
        "id": "env-machine-list",
        "name": "EnvMachineList",
        "title": "设备列表",
        "path": "/env-machine/list",
        "type": "menu",
        "component": "/views/env-machine/list",
        "parent_id": "env-machine-root",
        "order": 2,
        "keepAlive": True,  # 缓存页面，切换tab时保留筛选条件
    },
    {
        "id": "env-machine-upgrade",
        "name": "EnvMachineUpgrade",
        "title": "升级管理",
        "path": "/env-machine/upgrade",
        "type": "menu",
        "component": "/views/env-machine/upgrade",
        "parent_id": "env-machine-root",
        "order": 3,
    },
    {
        "id": "env-machine-config",
        "name": "EnvMachineConfig",
        "title": "设备配置",
        "path": "/env-machine/config",
        "type": "menu",
        "component": "/views/env-machine/config",
        "parent_id": "env-machine-root",
        "order": 4,
    },

    # ==================== 性能监控（一级菜单）====================
    {
        "id": "performance-monitor-root",
        "name": "PerformanceMonitor",
        "title": "性能监控",
        "path": "/performance-monitor",
        "type": "catalog",
        "icon": "ep:data-line",
        "order": 2,
        "parent_id": None,
    },
    # 性能监控子菜单
    {
        "id": "performance-monitor-main",
        "name": "PerformanceMonitorMain",
        "title": "性能监控",
        "path": "/performance-monitor",
        "type": "menu",
        "component": "/views/performance-monitor/index",
        "parent_id": "performance-monitor-root",
        "order": 1,
    },
    {
        "id": "performance-monitor-compare",
        "name": "PerformanceMonitorCompare",
        "title": "版本对比",
        "path": "/performance-monitor/compare",
        "type": "menu",
        "component": "/views/performance-monitor/compare",
        "parent_id": "performance-monitor-root",
        "order": 2,
    },

    # ==================== 测试报告（一级菜单）====================
    {
        "id": "test-report-root",
        "name": "TestReport",
        "title": "测试报告",
        "path": "/test-report",
        "type": "catalog",
        "icon": "ep:document",
        "order": 3,
        "parent_id": None,
    },
    # 测试报告子菜单
    {
        "id": "test-report-list",
        "name": "TestReportList",
        "title": "报告列表",
        "path": "/test-report/list",
        "type": "menu",
        "component": "/views/test-report/list/index",
        "parent_id": "test-report-root",
        "order": 1,
    },

    # ==================== 定时任务（一级菜单）====================
    {
        "id": "scheduler-root",
        "name": "Scheduler",
        "title": "定时任务",
        "path": "/scheduler",
        "type": "catalog",
        "icon": "mdi:clock-outline",
        "order": 4,
        "parent_id": None,
    },
    # 定时任务子菜单
    {
        "id": "scheduler-task",
        "name": "SchedulerTask",
        "title": "任务列表",
        "path": "/scheduler",
        "type": "menu",
        "component": "/views/scheduler/index",
        "parent_id": "scheduler-root",
        "order": 1,
    },
    {
        "id": "scheduler-log",
        "name": "SchedulerLog",
        "title": "执行日志",
        "path": "/scheduler/log",
        "type": "menu",
        "component": "/views/scheduler/log",
        "parent_id": "scheduler-root",
        "order": 2,
    },

    # ==================== 系统管理（一级菜单）====================
    {
        "id": "system-root",
        "name": "System",
        "title": "系统管理",
        "path": "/system",
        "type": "catalog",
        "icon": "ep:setting",
        "order": 5,
        "parent_id": None,
    },
    # 系统管理子菜单
    {
        "id": "system-user",
        "name": "SystemUser",
        "title": "用户管理",
        "path": "/system/user",
        "type": "menu",
        "component": "/views/_core/user/index",
        "parent_id": "system-root",
        "order": 1,
    },
    {
        "id": "system-role",
        "name": "SystemRole",
        "title": "角色管理",
        "path": "/system/role",
        "type": "menu",
        "component": "/views/_core/role/index",
        "parent_id": "system-root",
        "order": 2,
    },
    {
        "id": "system-menu",
        "name": "SystemMenu",
        "title": "菜单管理",
        "path": "/system/menu",
        "type": "menu",
        "component": "/views/_core/menu/index",
        "parent_id": "system-root",
        "order": 3,
    },
    {
        "id": "system-dept",
        "name": "SystemDept",
        "title": "部门管理",
        "path": "/system/dept",
        "type": "menu",
        "component": "/views/_core/dept/index",
        "parent_id": "system-root",
        "order": 4,
    },
    {
        "id": "system-login-log",
        "name": "SystemLoginLog",
        "title": "登录日志",
        "path": "/system/login-log",
        "type": "menu",
        "component": "/views/_core/login-log/index",
        "parent_id": "system-root",
        "order": 5,
    },
    {
        "id": "system-permission",
        "name": "SystemPermission",
        "title": "权限管理",
        "path": "/system/permission",
        "type": "menu",
        "component": "/views/_core/permission/index",
        "parent_id": "system-root",
        "order": 6,
    },
    {
        "id": "system-config-center",
        "name": "SystemConfigCenter",
        "title": "配置中心",
        "path": "/system/config-center",
        "type": "menu",
        "component": "/views/config-center/index",
        "parent_id": "system-root",
        "order": 7,
    },

    # ==================== 场景回放（一级菜单）====================
    {
        "id": "scenario-root",
        "name": "Scenario",
        "title": "场景回放",
        "path": "/scenario",
        "type": "catalog",
        "icon": "ep:video-camera",
        "order": 6,
        "parent_id": None,
    },
    {
        "id": "scenario-list",
        "name": "ScenarioList",
        "title": "场景列表",
        "path": "/scenario/list",
        "type": "menu",
        "component": "/views/scenario/list",
        "parent_id": "scenario-root",
        "order": 1,
        "keepAlive": True,
    },
    {
        "id": "scenario-atoms",
        "name": "ScenarioAtoms",
        "title": "原子方法",
        "path": "/scenario/atoms",
        "type": "menu",
        "component": "/views/scenario/atoms",
        "parent_id": "scenario-root",
        "order": 3,
    },
]


async def clear_and_init_menus():
    """清空菜单表并重新初始化所有菜单"""
    async with AsyncSessionLocal() as session:
        print("=" * 50)
        print("开始清空并重新初始化菜单...")
        print("=" * 50)

        # 1. 清空角色-菜单关联表
        await session.execute(text("DELETE FROM core_role_menu"))
        print("[1] 已清空角色-菜单关联表 (core_role_menu)")

        # 2. 清空菜单表
        await session.execute(delete(Menu))
        print("[2] 已清空菜单表 (core_menu)")

        # 3. 按顺序创建所有菜单
        print("\n[3] 开始创建菜单...")
        for menu_data in ALL_MENUS:
            menu = Menu(
                id=menu_data["id"],
                name=menu_data["name"],
                title=menu_data["title"],
                path=menu_data["path"],
                type=menu_data["type"],
                icon=menu_data.get("icon", ""),
                component=menu_data.get("component"),
                parent_id=menu_data.get("parent_id"),
                order=menu_data.get("order", 0),
                sort=menu_data.get("order", 0),
                keepAlive=menu_data.get("keepAlive", False),
            )
            session.add(menu)
            print(f"    创建: {menu_data['title']} ({menu_data['id']})")

        await session.commit()

        # 4. 为管理员角色分配菜单权限
        print("\n[4] 分配菜单权限给管理员角色...")
        result = await session.execute(
            text("SELECT id, name, code FROM core_role WHERE code = 'admin' OR code = 'super_admin' LIMIT 1")
        )
        admin_row = result.fetchone()

        if admin_row:
            admin_id = admin_row[0]
            admin_name = admin_row[1]
            admin_code = admin_row[2]
            print(f"    找到角色: {admin_name} ({admin_code})")

            for menu_data in ALL_MENUS:
                await session.execute(
                    text("INSERT INTO core_role_menu (role_id, menu_id) VALUES (:role_id, :menu_id)"),
                    {"role_id": admin_id, "menu_id": menu_data["id"]}
                )
                print(f"    分配: {menu_data['title']}")

            await session.commit()
        else:
            print("    [警告] 未找到管理员角色，请手动在角色管理中分配菜单权限")

        print("\n" + "=" * 50)
        print("菜单初始化完成！")
        print("菜单结构：")
        print("  设备管理 (order=1)")
        print("    - 设备监控")
        print("    - 设备列表")
        print("    - 升级管理")
        print("    - 设备配置")
        print("  性能监控 (order=2)")
        print("    - 性能监控")
        print("    - 版本对比")
        print("  测试报告 (order=3)")
        print("    - 报告列表")
        print("  定时任务 (order=4)")
        print("    - 任务列表")
        print("    - 执行日志")
        print("  系统管理 (order=5)")
        print("    - 用户管理")
        print("    - 角色管理")
        print("    - 菜单管理")
        print("    - 部门管理")
        print("    - 登录日志")
        print("    - 权限管理")
        print("    - 配置中心")
        print("  场景回放 (order=6)")
        print("    - 场景列表")
        print("请刷新前端页面查看。")
        print("=" * 50)


if __name__ == "__main__":
    asyncio.run(clear_and_init_menus())