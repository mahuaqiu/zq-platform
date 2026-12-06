#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_rework_contract.py
@Desc: 汇总重做的配置与清理项契约：新配置项有默认值，旧的 5 分钟分析任务不再存在
"""
import importlib
import json
from pathlib import Path

from app.config import settings
from core.test_report import scheduler as report_scheduler
from core.test_report import service as report_service

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCHEDULER_MODELS = ("core.scheduler.model.SchedulerJob", "core.scheduler.model.SchedulerLog")
ANALYZE_JOB_CODE = "test_report_analyze"


def test_refresh_settings_have_defaults():
    assert settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS == 2
    assert settings.TEST_REPORT_REFRESH_MAX_RETRIES == 5
    assert settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS == 10
    assert settings.TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS == 30


def test_analyze_timeout_setting_is_removed():
    """5 分钟分析任务已去掉，超时阈值配置随之删除"""
    assert not hasattr(settings, "ANALYZE_TIMEOUT_MINUTES")


def test_analyze_job_functions_are_removed():
    assert not hasattr(report_scheduler, "check_and_analyze_timeout_reports")
    assert not hasattr(report_service.TestReportSummaryService, "analyze_summary")


def test_seed_data_no_longer_defines_the_analyze_job():
    """任务留在种子数据里、函数却没了的话，调度器每次加载都会报「无法导入任务函数」"""
    seeds = json.loads((BACKEND_DIR / "db_init.json").read_text(encoding="utf-8"))
    scheduler_entries = [entry for entry in seeds if entry["model"] in SCHEDULER_MODELS]
    assert scheduler_entries  # 种子里确实有调度任务，下面的断言不是空转
    assert all(
        ANALYZE_JOB_CODE not in json.dumps(entry["fields"], ensure_ascii=False)
        for entry in scheduler_entries
    )

    init_script = (BACKEND_DIR / "scripts" / "init_scheduler_jobs.py").read_text(encoding="utf-8-sig")
    assert ANALYZE_JOB_CODE not in init_script
    assert "test_report_cleanup" in init_script  # 清理任务保留


def test_seeded_test_report_job_resolves_to_existing_function():
    module_path, _, function_name = "core.test_report.scheduler.cleanup_old_reports".rpartition(".")

    assert hasattr(importlib.import_module(module_path), function_name)
