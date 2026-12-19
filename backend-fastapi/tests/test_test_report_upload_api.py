#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@File: test_test_report_upload_api.py
@Desc: 上报接口单测：上传日志按 HTML 文件留痕、taskName / caseName 可选、超长字段截断、上报后触发汇总刷新
"""
from datetime import datetime

import pytest
from sqlalchemy import select

from core.test_report import api as report_api
from core.test_report.model import TestReportDetail
from core.test_report.schema import FailReportCreate, TestReportDetailResponse
from tests.report_test_support import T0, add_upload, read_upload_logs, seed


class FakeUploadFile:
    def __init__(self, filename):
        self.filename = filename

    async def read(self, size=-1):
        return b"<html>report</html>"


class EmptyResult:
    """查询不到任何行时的结果对象"""

    def scalar_one_or_none(self):
        return None


class RecordingQueue:
    """替身队列：只记录入队的任务 ID"""

    def __init__(self):
        self.requested = []

    def request(self, task_id):
        self.requested.append(task_id)


@pytest.fixture
def upload_env(tmp_path, monkeypatch):
    """HTML 落到临时目录；不带聚合过滤；刷新队列换成记录器"""
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")
    monkeypatch.setattr(report_api.settings, "TEST_REPORT_HTML_PATH", str(tmp_path))
    queue = RecordingQueue()
    monkeypatch.setattr(report_api, "summary_refresh_queue", queue)
    return queue


async def upload(db, file_name="a.html", **overrides):
    # 直接调用端点函数时 Form 默认值不会被解析，所有参数都显式传
    params = dict(
        taskProjectID="t-1", round=1, testcaseBlockID="blk-1", taskName=None, caseName=None,
        file=FakeUploadFile(file_name), db=db,
    )
    params.update(overrides)
    return await report_api.upload_html(**params)


class TestUploadLog:
    async def test_each_html_file_in_same_block_gets_its_own_row(self, report_db, upload_env):
        """同一个 block 目录下分批上传多个 HTML：各留一行，互不覆盖"""
        await upload(report_db, "a.html")
        await upload(report_db, "b.html", taskName="登录回归")
        await upload(report_db, "c.html", taskName="登录回归")

        logs = read_upload_logs(report_db, "t-1")
        assert [(log.round, log.testcase_block_id, log.file_name) for log in logs] == [
            (1, "blk-1", "a.html"), (1, "blk-1", "b.html"), (1, "blk-1", "c.html"),
        ]

    async def test_reuploading_same_file_updates_instead_of_adding(self, report_db, upload_env, monkeypatch):
        await upload(report_db, "a.html")

        monkeypatch.setattr(report_api.settings, "TEST_REPORT_EXTERNAL_BASE_URL", "http://host-b")
        await upload(report_db, "a.html", taskName="登录回归")

        logs = read_upload_logs(report_db, "t-1")
        assert len(logs) == 1
        assert logs[0].file_url == "http://host-b/test-reports-html/t-1/1/blk-1/a.html"
        assert logs[0].task_name == "登录回归"  # 后补的 taskName 会写上

    async def test_task_name_is_optional_and_truncated_to_100(self, report_db, upload_env):
        await upload(report_db, "a.html")
        await upload(report_db, "b.html", taskName="名" * 150)

        logs = {log.file_name: log for log in read_upload_logs(report_db, "t-1")}
        assert logs["a.html"].task_name is None
        assert logs["b.html"].task_name == "名" * 100

    async def test_case_name_is_optional_and_truncated_to_200(self, report_db, upload_env):
        """成功与失败的用例都带用例名；不带就是 None，超长截断"""
        await upload(report_db, "a.html")
        await upload(report_db, "b.html", taskName="登录回归", caseName="名" * 250)

        logs = {log.file_name: log for log in read_upload_logs(report_db, "t-1")}
        assert logs["a.html"].case_name is None
        assert logs["b.html"].case_name == "名" * 200

    async def test_reuploading_same_file_fills_in_case_name(self, report_db, upload_env):
        """老执行器传的行没有用例名：带 caseName 重传同一个文件时补上，不新增行"""
        await upload(report_db, "a.html")

        await upload(report_db, "a.html", caseName="用例A")

        logs = read_upload_logs(report_db, "t-1")
        assert len(logs) == 1
        assert logs[0].case_name == "用例A"

    async def test_unique_key_conflict_falls_back_to_updating_existing_row(self, report_db, upload_env):
        """并发重复上传撞唯一键：回滚后改成更新已存在的那一行，不新增也不报错"""
        add_upload(report_db, "t-1", 1, "a.html")  # 另一个请求已经提交了同一个文件
        await seed(report_db)
        real_execute = report_db.execute
        state = {"blind": True}

        async def execute_once_blind(stmt):
            # 第一次查上传日志时假装没查到（那时对方还没提交）
            if state["blind"] and "FROM test_report_upload_log" in str(stmt):
                state["blind"] = False
                return EmptyResult()
            return await real_execute(stmt)

        report_db.execute = execute_once_blind

        response = await upload(report_db, "a.html")

        assert response.message == "上传成功"
        logs = read_upload_logs(report_db, "t-1")
        assert len(logs) == 1
        assert logs[0].file_url == response.data["url"]


class TestRefreshTrigger:
    async def test_upload_requests_summary_refresh(self, report_db, upload_env):
        await upload(report_db, "a.html")

        assert upload_env.requested == ["t-1"]

    async def test_fail_report_requests_summary_refresh(self, report_db, upload_env):
        response = await report_api.report_fail(
            FailReportCreate(
                taskProjectID="t-2", taskName="登录回归", caseName="用例A", caseFailStep="步骤A",
                caseFailLog="log", failReason="reason", round=1, testcaseBlockID="blk-1",
                logUrl=None, failTime=T0,
            ),
            db=report_db,
        )

        assert response.message == "上报成功"
        assert upload_env.requested == ["t-2"]

    async def test_fail_report_truncates_overlong_fields_instead_of_rejecting(self, report_db, upload_env):
        """失败步骤 / 失败原因超过表字段长度时截断入库，不因超长丢掉失败记录"""
        response = await report_api.report_fail(
            FailReportCreate(
                taskProjectID="t-3", taskName="登录回归", caseName="用例A", caseFailStep="步" * 150,
                caseFailLog="log", failReason="因" * 800, round=1, testcaseBlockID="blk-1",
                logUrl=None, failTime=T0,
            ),
            db=report_db,
        )

        assert response.message == "上报成功"
        rows = report_db.read(select(TestReportDetail).where(TestReportDetail.task_project_id == "t-3"))
        assert len(rows) == 1
        assert rows[0][0].case_fail_step == "步" * 100
        assert rows[0][0].fail_reason == "因" * 500

    async def test_filtered_out_task_is_neither_stored_nor_queued(self, report_db, monkeypatch, tmp_path):
        """聚合配置过滤掉的任务：不落库、不入队"""
        monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", '{"g": ["t-known"]}')
        monkeypatch.setattr(report_api.settings, "TEST_REPORT_HTML_PATH", str(tmp_path))
        queue = RecordingQueue()
        monkeypatch.setattr(report_api, "summary_refresh_queue", queue)

        response = await upload(report_db, "a.html", taskProjectID="t-other")

        assert response.message == "上传成功"
        assert read_upload_logs(report_db, "t-other") == []
        assert queue.requested == []


class TestFailTimeBase:
    """库里时间统一存 UTC 裸时间：上报的失败时间和 upload_time / execute_time 必须在同一时基上"""

    async def test_fail_time_is_stored_as_utc(self, report_db, upload_env):
        """Agent 上报的 failTime 是不带时区的北京时间：入库前换成 UTC"""
        await report_api.report_fail(
            FailReportCreate(
                taskProjectID="t-utc", taskName="登录回归", caseName="用例A", caseFailStep="步骤A",
                caseFailLog="log", failReason="reason", round=1, testcaseBlockID="blk-1",
                logUrl=None, failTime=datetime(2026, 12, 18, 22, 55),
            ),
            db=report_db,
        )

        rows = report_db.read(select(TestReportDetail).where(TestReportDetail.task_project_id == "t-utc"))
        assert rows[0][0].fail_time == datetime(2026, 12, 18, 14, 55)

    def test_detail_response_marks_fail_time_as_utc(self):
        """明细接口的 failTime 带 Z 输出，前端 new Date() 才会转成本地时间"""
        item = TestReportDetailResponse(
            id="1", task_project_id="t-utc", task_name="登录回归", case_name="用例A",
            case_fail_step="步骤A", case_fail_log="log", round=1,
            fail_time=datetime(2026, 12, 18, 14, 55), sys_create_datetime=datetime(2026, 12, 18, 14, 55),
        )

        assert item.model_dump(mode="json", by_alias=True)["failTime"] == "2026-12-18T14:55:00Z"
