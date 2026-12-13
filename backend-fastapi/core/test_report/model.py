#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告模型 - Test Report Model
"""
from sqlalchemy import Column, String, Integer, Text, DateTime, Index, JSON
from sqlalchemy.sql import func

from app.base_model import BaseModel


class TestReportDetail(BaseModel):
    """测试报告失败明细表"""
    __tablename__ = "test_report_detail"

    task_project_id = Column(String(21), nullable=False, index=True, comment="任务项目ID")  # 原 task_id
    task_name = Column(String(100), nullable=False, comment="任务名称")
    case_name = Column(String(200), nullable=False, comment="用例标题")
    case_fail_step = Column(String(100), nullable=False, comment="失败步骤名称")
    case_fail_log = Column(Text, nullable=False, comment="失败日志")
    fail_reason = Column(String(500), nullable=False, comment="失败原因")
    round = Column(Integer, nullable=False, comment="执行轮次")  # 原 case_round
    testcase_block_id = Column(String(200), nullable=False, comment="用例块ID")  # 新增
    log_url = Column(String(500), nullable=True, comment="完整日志地址")
    fail_time = Column(DateTime, nullable=False, comment="失败时间")

    __table_args__ = (
        Index('idx_task_case_round', 'task_project_id', 'case_name', 'round'),
    )


class TestReportSummary(BaseModel):
    """测试报告汇总表"""
    __tablename__ = "test_report_summary"

    task_project_id = Column(String(21), nullable=False, unique=True, comment="任务项目ID")  # 原 task_id
    task_name = Column(String(100), nullable=False, index=True, comment="任务名称")
    task_base_name = Column(String(100), nullable=True, index=True, comment="任务基础名称")
    total_cases = Column(Integer, nullable=False, comment="用例总数（第1轮上传的HTML文件数）")
    execute_total = Column(Integer, nullable=False, default=0, comment="执行总数（所有轮次上传的HTML文件数）")  # 新增
    fail_total = Column(Integer, nullable=False, default=0, comment="失败总数")
    pass_rate = Column(String(10), nullable=False, default="0%", comment="通过率")
    compare_change = Column(Integer, nullable=True, comment="同比变化")
    last_fail_total = Column(Integer, nullable=True, comment="上次执行失败数")
    round_stats = Column(JSON, nullable=True, comment="轮次统计")
    fail_always = Column(Integer, nullable=True, default=0, comment="每轮都失败数")
    fail_unstable = Column(Integer, nullable=True, default=0, comment="不稳定用例数")
    step_distribution = Column(JSON, nullable=True, comment="失败步骤分布")
    task_project_ids = Column(JSON, nullable=True, comment="子任务ID列表，仅聚合任务有值")  # 新增
    ai_analysis = Column(Text, nullable=True, comment="AI分析结论")
    analysis_status = Column(String(20), nullable=True, default="pending", comment="分析状态")
    execute_time = Column(DateTime, nullable=True, index=True, comment="执行时间")
    last_report_time = Column(DateTime, nullable=True, index=True, comment="最后上报时间")
    last_event_time = Column(DateTime, nullable=True, comment="最近一次重算时原始数据的最新时间，读时校验用")  # 新增
    raw_purged_at = Column(DateTime, nullable=True, comment="原始记录被清理的时间，非空后汇总冻结不再重算")  # 新增

    @property
    def pass_total(self) -> int:
        """成功总数 = 用例总数 − 最终失败（接口计算，不落库）"""
        return self.total_cases - self.fail_total


class TestReportUploadLog(BaseModel):
    """测试报告上传日志表（一行 = 一个 HTML 文件 = 一条用例的一次执行）"""
    __tablename__ = "test_report_upload_log"

    task_project_id = Column(String(21), nullable=False, index=True, comment="任务项目ID")
    round = Column(Integer, nullable=False, comment="执行轮次")
    testcase_block_id = Column(String(200), nullable=False, comment="用例块ID")
    file_name = Column(String(100), nullable=False, comment="文件名")
    file_url = Column(String(500), nullable=False, comment="文件访问URL")
    upload_time = Column(DateTime, nullable=False, server_default=func.now(), index=True, comment="上传时间")
    task_name = Column(String(100), nullable=True, comment="任务名称（上报时可选携带）")  # 新增
    case_name = Column(String(200), nullable=True, comment="用例名称（上报时可选携带，成功与失败都带）")  # 新增

    __table_args__ = (
        Index('idx_task_round_block_file', 'task_project_id', 'round', 'testcase_block_id', 'file_name', unique=True),
    )