#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告 Schema - Test Report Schema
"""
from typing import Optional, List
from datetime import datetime, timezone
from pydantic import BaseModel, Field, field_serializer

from app.base_schema import PaginatedResponse


class UTCDateTimeResponse(BaseModel):
    """日报、列表和汇总响应中的无时区时间统一按 UTC 输出。"""

    @field_serializer("*", check_fields=False, when_used="json")
    def serialize_datetime_as_utc(self, value):
        if not isinstance(value, datetime):
            return value
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        else:
            value = value.astimezone(timezone.utc)
        return value.isoformat().replace("+00:00", "Z")


# ==================== 明细相关 ====================

class FailReportCreate(BaseModel):
    """失败记录上报请求"""
    task_project_id: str = Field(..., alias="taskProjectID", description="任务项目ID")
    task_name: str = Field(..., alias="taskName", description="任务名称")
    case_name: str = Field(..., alias="caseName", description="用例标题")
    case_fail_step: str = Field(..., alias="caseFailStep", description="失败步骤")
    case_fail_log: str = Field(..., alias="caseFailLog", description="失败日志")
    fail_reason: str = Field(..., alias="failReason", description="失败原因")
    round: int = Field(..., alias="round", description="执行轮次")
    testcase_block_id: str = Field(..., alias="testcaseBlockID", description="用例块ID")
    log_url: Optional[str] = Field(None, alias="logUrl", description="完整日志HTML文件URL，用于iframe展示")
    fail_time: datetime = Field(..., alias="failTime", description="失败时间")

    class Config:
        populate_by_name = True


class TestReportDetailResponse(BaseModel):
    """明细响应"""
    id: str
    task_project_id: str = Field(..., alias="taskProjectID")
    task_name: str = Field(..., alias="taskName")
    case_name: str = Field(..., alias="caseName")
    case_fail_step: str = Field(..., alias="caseFailStep")
    case_fail_log: str = Field(..., alias="caseFailLog")
    fail_reason: Optional[str] = Field(None, alias="failReason")
    round: int = Field(..., alias="round")
    testcase_block_id: Optional[str] = Field(None, alias="testcaseBlockID")
    log_url: Optional[str] = Field(None, alias="logUrl")
    fail_time: Optional[datetime] = Field(None, alias="failTime")
    sys_create_datetime: datetime = Field(..., alias="createTime")

    class Config:
        populate_by_name = True
        from_attributes = True


# ==================== 汇总相关 ====================

class RoundStatItem(BaseModel):
    """轮次统计项"""
    round: int
    fail_count: int


class StepDistributionItem(BaseModel):
    """失败步骤分布项"""
    step: str
    count: int


class TestReportSummaryResponse(UTCDateTimeResponse):
    """汇总响应"""
    id: str
    task_project_id: str = Field(..., alias="taskProjectID")
    task_name: str = Field(..., alias="taskName")
    total_cases: int = Field(..., alias="totalCases")
    execute_total: int = Field(..., alias="executeTotal")
    fail_total: int = Field(..., alias="failTotal")
    pass_total: int = Field(..., alias="passTotal")  # 成功总数 = 用例总数 − 最终失败，接口计算
    pass_rate: str = Field(..., alias="passRate")
    compare_change: Optional[int] = Field(None, alias="compareChange")
    last_fail_total: Optional[int] = Field(None, alias="lastFailTotal")
    round_stats: Optional[List[RoundStatItem]] = Field(None, alias="roundStats")
    fail_always: Optional[int] = Field(None, alias="failAlways")
    fail_unstable: Optional[int] = Field(None, alias="failUnstable")
    step_distribution: Optional[List[StepDistributionItem]] = Field(None, alias="stepDistribution")
    ai_analysis: Optional[str] = Field(None, alias="aiAnalysis")
    analysis_status: Optional[str] = Field(None, alias="analysisStatus")
    execute_time: Optional[datetime] = Field(None, alias="executeTime")

    class Config:
        populate_by_name = True
        from_attributes = True


class TestReportListItem(UTCDateTimeResponse):
    """列表项响应"""
    id: str
    task_project_id: str = Field(..., alias="taskProjectID")
    task_name: str = Field(..., alias="taskName")
    execute_time: Optional[datetime] = Field(None, alias="executeTime")
    total_cases: int = Field(..., alias="totalCases")
    execute_total: int = Field(..., alias="executeTotal")
    fail_total: int = Field(..., alias="failTotal")
    pass_total: int = Field(..., alias="passTotal")  # 成功总数 = 用例总数 − 最终失败，接口计算
    pass_rate: str = Field(..., alias="passRate")
    compare_change: Optional[int] = Field(None, alias="compareChange")
    rounds: Optional[int] = Field(None, description="最大执行轮次")

    class Config:
        populate_by_name = True
        from_attributes = True


class AggregatedReportSummaryResponse(UTCDateTimeResponse):
    """聚合后的报告汇总响应"""
    id: str
    taskProjectID: str
    taskName: str
    totalCases: int
    executeTotal: int
    failTotal: int
    passTotal: int = 0  # 成功总数，组内各子任务的和
    passRate: str
    compareChange: int = 0
    rounds: Optional[int] = None
    roundStats: Optional[List[RoundStatItem]] = None
    failAlways: int = 0
    failUnstable: int = 0
    stepDistribution: Optional[List[StepDistributionItem]] = None
    executeTime: Optional[datetime] = None

    class Config:
        populate_by_name = True


class DailySummaryResponse(UTCDateTimeResponse):
    """日报摘要"""
    taskCount: int = 0
    totalCases: int = 0
    failTotal: int = 0
    avgPassRate: str = "0%"
    comparePrevDay: Optional[int] = None
    lastUpdateTime: Optional[datetime] = None


class ReportListResponse(PaginatedResponse):
    """报告列表响应（日报模式附带摘要）"""
    dailySummary: Optional[DailySummaryResponse] = None


class DailyStatItem(BaseModel):
    """每日状态点"""
    date: str
    taskCount: int = 0
    totalCases: int = 0
    failTotal: int = 0
    hasFail: bool = False


class DailyStatsResponse(BaseModel):
    """日期横条状态点响应"""
    items: List[DailyStatItem] = []


class CaseLogResponse(BaseModel):
    """用例完整日志地址"""
    logUrl: Optional[str] = None


class DetailCounts(BaseModel):
    """明细分类计数"""
    all: int = 0
    finalFail: int = 0
    alwaysFail: int = 0
    unstable: int = 0


class DetailListResponse(PaginatedResponse[TestReportDetailResponse]):
    """明细列表响应（附带分类计数）"""
    counts: Optional[DetailCounts] = None


# ==================== 上传相关 ====================

class UploadResponse(BaseModel):
    """上传响应"""
    url: str = Field(..., description="HTML 文件访问 URL")
