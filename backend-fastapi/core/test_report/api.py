#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告 API - Test Report API
"""
import asyncio
import re
import shutil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File, Form
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.base_schema import ResponseModel
from utils.logging_config import get_logger

from core.test_report.schema import (
    FailReportCreate,
    TestReportDetailResponse,
    TestReportSummaryResponse,
    TestReportListItem,
    AggregatedReportSummaryResponse,
    DailySummaryResponse,
    DailyStatsResponse,
    CaseLogResponse,
    ReportListResponse,
    DetailCounts,
    DetailListResponse,
)
from core.test_report.service import (
    TestReportSummaryService,
    TestReportDetailQueryService,
)
from core.test_report.model import TestReportDetail, TestReportUploadLog, TestReportSummary
from core.test_report.refresh_queue import summary_refresh_queue
from core.test_report.utils import (
    should_store_task,
    business_day_range,
    extract_rounds,
    resolve_aggregation_task_ids,
    to_utc_naive,
    utc_now,
)


logger = get_logger("api.test_report")

# 上传 HTML 大小上限：防止超大文件整读进内存 / 长时间占用事件循环
MAX_HTML_UPLOAD_BYTES = 100 * 1024 * 1024


def _write_html_file(storage_path: Path, file_path: Path, content: bytes) -> None:
    """在独立线程中写盘，避免阻塞事件循环"""
    storage_path.mkdir(parents=True, exist_ok=True)
    with open(file_path, "wb") as f:
        f.write(content)


def _cleanup_html_dir(html_path: Path) -> bool:
    """在独立线程中清理 HTML 目录，返回目录是否存在"""
    if not html_path.exists():
        return False
    shutil.rmtree(html_path)
    return True


# 上传日志里任务名称字段的最大长度
MAX_TASK_NAME_LENGTH = 100


def _normalize_task_name(task_name: Optional[str]) -> Optional[str]:
    """上报携带的任务名称：没带就是 None；超过 100 字符截断，不拒绝上传"""
    if not task_name:
        return None
    return task_name[:MAX_TASK_NAME_LENGTH]


# 上传日志里用例名称字段的最大长度
MAX_CASE_NAME_LENGTH = 200


def _normalize_case_name(case_name: Optional[str]) -> Optional[str]:
    """上报携带的用例名称：没带就是 None；超过 200 字符截断，不拒绝上传"""
    if not case_name:
        return None
    return case_name[:MAX_CASE_NAME_LENGTH]


# 失败明细里失败步骤 / 失败原因字段的最大长度
MAX_FAIL_STEP_LENGTH = 100
MAX_FAIL_REASON_LENGTH = 500


async def save_upload_log(
    db: AsyncSession,
    task_project_id: str,
    round: int,
    testcase_block_id: str,
    file_name: str,
    url: str,
    task_name: Optional[str] = None,
    case_name: Optional[str] = None,
) -> None:
    """写入或更新一行上传日志：一个 HTML 文件一行，同一个文件重复上传只更新地址和时间"""
    # 数据库列没有时区，统一存 UTC，避免依赖 PostgreSQL 会话时区。
    upload_time = utc_now()

    async def load_record() -> Optional[TestReportUploadLog]:
        result = await db.execute(
            select(TestReportUploadLog).where(
                TestReportUploadLog.task_project_id == task_project_id,
                TestReportUploadLog.round == round,
                TestReportUploadLog.testcase_block_id == testcase_block_id,
                TestReportUploadLog.file_name == file_name,
                TestReportUploadLog.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    def apply_update(record: TestReportUploadLog) -> None:
        record.file_url = url
        record.upload_time = upload_time
        if task_name:
            record.task_name = task_name
        if case_name:
            record.case_name = case_name

    record = await load_record()
    if record is not None:
        apply_update(record)
    else:
        db.add(TestReportUploadLog(
            task_project_id=task_project_id,
            round=round,
            testcase_block_id=testcase_block_id,
            file_name=file_name,
            file_url=url,
            upload_time=upload_time,
            task_name=task_name,
            case_name=case_name,
        ))

    try:
        await db.commit()
    except IntegrityError:
        # 并发重复上传撞唯一键：回滚后改成更新已存在的那一行
        await db.rollback()
        record = await load_record()
        if record is not None:
            apply_update(record)
            await db.commit()


router = APIRouter(prefix="/test-report", tags=["测试报告"])


# ==================== 上报接口 ====================

@router.post("/fail", response_model=ResponseModel, summary="推送失败用例记录")
async def report_fail(
    data: FailReportCreate,
    db: AsyncSession = Depends(get_db)
):
    """推送失败用例记录"""
    # 检查是否应该存储（聚合配置过滤）
    if not should_store_task(data.task_project_id):
        return ResponseModel(message="上报成功")

    # 有长度上限的字段超长时截断：失败记录丢了比字段被截更糟
    # Agent 上报的 failTime 是不带时区的本地时间（datetime.now().isoformat()），
    # 入库前换成 UTC，和 upload_time / execute_time 落在同一时基上。
    detail = TestReportDetail(
        task_project_id=data.task_project_id,
        task_name=data.task_name[:MAX_TASK_NAME_LENGTH],
        case_name=data.case_name[:MAX_CASE_NAME_LENGTH],
        case_fail_step=data.case_fail_step[:MAX_FAIL_STEP_LENGTH],
        case_fail_log=data.case_fail_log,
        fail_reason=data.fail_reason[:MAX_FAIL_REASON_LENGTH],
        round=data.round,
        testcase_block_id=data.testcase_block_id,
        log_url=data.log_url,
        fail_time=to_utc_naive(data.fail_time),
    )
    db.add(detail)
    await db.commit()

    # 触发汇总重算：只是入队（内存集合），不等待计算
    summary_refresh_queue.request(data.task_project_id)

    return ResponseModel(message="上报成功")


@router.post("/upload", response_model=ResponseModel, summary="上传测试报告 HTML")
async def upload_html(
    taskProjectID: str = Form(..., description="任务项目ID"),
    round: int = Form(..., description="执行轮次"),
    testcaseBlockID: str = Form(..., description="用例块ID"),
    taskName: Optional[str] = Form(None, description="任务名称（可选，超过100字符截断）"),
    caseName: Optional[str] = Form(None, description="用例名称（可选，超过200字符截断）"),
    file: UploadFile = File(..., description="HTML 文件"),
    db: AsyncSession = Depends(get_db)
):
    """上传测试报告 HTML 文件"""
    # 检查是否应该存储（聚合配置过滤）
    if not should_store_task(taskProjectID):
        return ResponseModel(message="上传成功")

    # 验证 taskProjectID 格式
    if not re.match(r'^[\w\-]+$', taskProjectID):
        raise HTTPException(status_code=400, detail="taskProjectID 格式无效")

    # 验证 testcaseBlockID 格式
    if not re.match(r'^[\w\-]+$', testcaseBlockID):
        raise HTTPException(status_code=400, detail="testcaseBlockID 格式无效")

    # 验证文件扩展名
    if not file.filename or not file.filename.endswith(".html"):
        raise HTTPException(status_code=400, detail="仅支持 .html 文件")

    safe_filename = Path(file.filename).name

    # 构建存储路径
    storage_path = Path(settings.TEST_REPORT_HTML_PATH) / taskProjectID / str(round) / testcaseBlockID

    file_path = storage_path / safe_filename
    # 限流读取：多读 1 字节用于判断超限，避免无上限整读进内存
    content = await file.read(MAX_HTML_UPLOAD_BYTES + 1)
    if len(content) > MAX_HTML_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="HTML 文件过大（上限 100MB）")
    try:
        # 写盘放到线程池，避免同步 IO 阻塞事件循环
        await asyncio.to_thread(_write_html_file, storage_path, file_path, content)
    except IOError as e:
        raise HTTPException(status_code=500, detail=f"文件保存失败: {str(e)}")

    # 构建完整 URL
    url = f"{settings.TEST_REPORT_EXTERNAL_BASE_URL}/test-reports-html/{taskProjectID}/{round}/{testcaseBlockID}/{safe_filename}"

    # 记录上传日志：按「任务 + 轮次 + block + 文件名」判重
    await save_upload_log(
        db,
        task_project_id=taskProjectID,
        round=round,
        testcase_block_id=testcaseBlockID,
        file_name=safe_filename,
        url=url,
        task_name=_normalize_task_name(taskName),
        case_name=_normalize_case_name(caseName),
    )

    # 触发汇总重算：只是入队（内存集合），不等待计算
    summary_refresh_queue.request(taskProjectID)

    return ResponseModel(message="上传成功", data={"url": url})


# ==================== 查询接口 ====================

@router.get("", response_model=ReportListResponse, summary="获取报告列表")
async def get_report_list(
    page: int = Query(default=1, ge=1, description="页码"),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize", description="每页数量"),
    task_name: Optional[str] = Query(None, alias="taskName", description="任务名称筛选"),
    business_date: Optional[str] = Query(None, alias="businessDate", description="业务日 YYYY-MM-DD（业务时区），窗口 [D-1 15:00, D 15:00)"),
    db: AsyncSession = Depends(get_db)
):
    """获取报告列表（支持任务名称筛选、分页、聚合显示、业务日过滤）"""
    if business_date:
        try:
            business_day_range(business_date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    aggregation_map = settings.task_aggregation_map

    if aggregation_map:
        # 使用聚合列表
        items, total, daily_summary = await TestReportSummaryService.get_aggregated_list(
            db, page=page, page_size=page_size, task_name=task_name, business_date=business_date
        )
        response_items = [
            AggregatedReportSummaryResponse(
                id=item.id,
                taskProjectID=item.aggregated_name,
                taskName=item.task_name,
                totalCases=item.total_cases,
                executeTotal=item.execute_total,
                failTotal=item.fail_total,
                passTotal=item.pass_total,
                passRate=item.pass_rate,
                compareChange=item.compare_change,
                rounds=extract_rounds(item.round_stats),
                roundStats=item.round_stats,
                failAlways=item.fail_always,
                failUnstable=item.fail_unstable,
                stepDistribution=item.step_distribution,
                executeTime=item.execute_time,
            )
            for item in items
        ]
    else:
        # 无聚合配置，使用原始列表
        items, total, daily_summary = await TestReportSummaryService.get_list_with_filter(
            db, page=page, page_size=page_size, task_name=task_name, business_date=business_date
        )
        response_items = []
        for item in items:
            li = TestReportListItem.model_validate(item)
            li.rounds = extract_rounds(item.round_stats)
            response_items.append(li)

    response = ReportListResponse(items=response_items, total=total)
    if daily_summary:
        response.dailySummary = DailySummaryResponse(**daily_summary)
    return response


@router.get("/daily-stats", response_model=DailyStatsResponse, summary="最近 N 个业务日状态点")
async def get_daily_stats(
    days: int = Query(default=14, ge=1, le=31, description="天数（含今天业务日）"),
    db: AsyncSession = Depends(get_db)
):
    """日期横条状态点数据（平铺/聚合两模式）

    与本路由的列表/明细一样直接返回数据：前端请求客户端按响应体原样读取，
    包一层 code/data 会让页面取不到 items。
    """
    stats = await TestReportSummaryService.get_daily_stats(db, days)
    return DailyStatsResponse(items=stats)


@router.get("/summary/{task_id}", response_model=TestReportSummaryResponse, summary="获取报告汇总")
async def get_report_summary(
    task_id: str,
    db: AsyncSession = Depends(get_db)
):
    """获取单个报告汇总（支持聚合名或 task_project_id）"""
    summary = await TestReportSummaryService.get_aggregated_summary(db, task_id)
    if not summary:
        raise HTTPException(status_code=404, detail="报告不存在")

    # 判断是否为聚合结果
    aggregation_map = settings.task_aggregation_map
    if task_id in aggregation_map:
        # 聚合结果，返回聚合响应
        return TestReportSummaryResponse(
            id=summary.aggregated_name,
            task_project_id=summary.aggregated_name,
            task_name=summary.task_name,
            total_cases=summary.total_cases,
            execute_total=summary.execute_total,
            fail_total=summary.fail_total,
            pass_total=summary.pass_total,
            pass_rate=summary.pass_rate,
            compare_change=summary.compare_change,
            last_fail_total=None,
            round_stats=summary.round_stats,
            fail_always=summary.fail_always,
            fail_unstable=summary.fail_unstable,
            step_distribution=summary.step_distribution,
            ai_analysis=None,
            analysis_status=None,
            execute_time=summary.execute_time,
        )

    return TestReportSummaryResponse.model_validate(summary)


@router.get("/detail/{task_id}", response_model=DetailListResponse, summary="获取报告明细")
async def get_report_detail(
    task_id: str,
    category: str = Query(default="all", description="分类筛选: all/final_fail/always_fail/unstable"),
    db: AsyncSession = Depends(get_db)
):
    """获取报告明细列表（支持聚合名或 task_project_id，响应附带分类计数）"""
    aggregation_map = settings.task_aggregation_map

    # 获取 task_project_ids 列表
    if task_id in aggregation_map:
        task_project_ids = aggregation_map[task_id]
    else:
        # 非聚合名，检查汇总是否存在
        summary = await TestReportSummaryService.get_by_task_id(db, task_id)
        if not summary:
            raise HTTPException(status_code=404, detail="报告不存在")
        task_project_ids = [task_id]

    # 最后一轮取上传日志与失败记录的最大轮次，分类计数和分类列表共用，与汇总口径一致
    last_round = await TestReportDetailQueryService.get_last_round(db, task_project_ids)

    counts = await TestReportDetailQueryService.get_category_counts(db, task_project_ids, last_round)

    details = await TestReportDetailQueryService.get_details_by_category(
        db, task_project_ids, category, last_round
    )

    response_items = [TestReportDetailResponse.model_validate(d) for d in details]
    return DetailListResponse(
        items=response_items,
        total=len(response_items),
        counts=DetailCounts(**counts),
    )


@router.get("/log/{task_id}/{case_name}", response_model=CaseLogResponse, summary="获取用例完整日志")
async def get_case_log(
    task_id: str,
    case_name: str,
    db: AsyncSession = Depends(get_db)
):
    """获取用例完整日志地址"""
    from sqlalchemy import select

    result = await db.execute(
        select(TestReportDetail).where(
            TestReportDetail.task_project_id == task_id,
            TestReportDetail.case_name == case_name,
            TestReportDetail.is_deleted.is_(False)
        ).order_by(TestReportDetail.round.desc()).limit(1)
    )
    detail = result.scalar_one_or_none()

    if not detail:
        raise HTTPException(status_code=404, detail="用例记录不存在")

    # 直接返回数据而不是包 code/data，原因同 /daily-stats
    return CaseLogResponse(logUrl=detail.log_url)


# ==================== 删除接口 ====================

@router.delete("/{summary_id}", response_model=ResponseModel, summary="删除报告")
async def delete_report(
    summary_id: str,
    db: AsyncSession = Depends(get_db)
):
    """删除报告（软删除数据 + 清理HTML文件；支持聚合名）"""
    aggregation_task_ids = resolve_aggregation_task_ids(summary_id)
    if aggregation_task_ids:
        # 聚合名：查组内 summaries 收集 task_project_ids
        result = await db.execute(
            select(TestReportSummary).where(
                TestReportSummary.task_project_id.in_(aggregation_task_ids),
                TestReportSummary.is_deleted.is_(False)
            )
        )
        group_summaries = list(result.scalars().all())
        if not group_summaries:
            raise HTTPException(status_code=404, detail="报告不存在")
        summary = group_summaries[0]
        task_project_ids = [s.task_project_id for s in group_summaries]
    else:
        # 获取 Summary
        summary = await db.get(TestReportSummary, summary_id)
        if not summary or summary.is_deleted:
            raise HTTPException(status_code=404, detail="报告不存在")

        # 获取子任务列表
        task_project_ids = summary.task_project_ids or [summary.task_project_id]

    # 验证 task_project_ids 不为空
    if not task_project_ids:
        raise HTTPException(status_code=400, detail="任务ID列表为空，无法删除")

    try:
        # 第一步：软删除所有数据库记录（不进行文件操作）
        for task_project_id in task_project_ids:
            if not task_project_id:
                logger.warning(f"跳过空的 task_project_id: summary_id={summary_id}")
                continue

            # 删除 Detail（仅删除未软删除的记录）
            await db.execute(
                update(TestReportDetail)
                .where(
                    TestReportDetail.task_project_id == task_project_id,
                    TestReportDetail.is_deleted.is_(False)
                )
                .values(is_deleted=True)
            )
            # 删除 UploadLog（仅删除未软删除的记录）
            await db.execute(
                update(TestReportUploadLog)
                .where(
                    TestReportUploadLog.task_project_id == task_project_id,
                    TestReportUploadLog.is_deleted.is_(False)
                )
                .values(is_deleted=True)
            )

        # 删除 Summary
        summary.is_deleted = True

        # 第二步：提交数据库事务（确保数据一致性）
        await db.commit()
        logger.info(f"数据库删除成功: summary_id={summary_id}, task_project_ids={task_project_ids}")

        # 第三步：清理HTML文件目录（在事务提交成功后执行）
        # 注意：文件删除失败不影响已提交的数据库状态，仅记录日志
        for task_project_id in task_project_ids:
            if not task_project_id:
                continue

            html_path = Path(settings.TEST_REPORT_HTML_PATH) / task_project_id
            try:
                # 目录删除放到线程池，避免同步 IO 阻塞事件循环
                removed = await asyncio.to_thread(_cleanup_html_dir, html_path)
                if removed:
                    logger.info(f"已清理HTML文件目录: {html_path}")
            except OSError as e:
                # 文件删除失败仅记录警告，不影响响应结果
                logger.warning(f"清理HTML文件目录失败（数据库已删除）: {html_path}, error={e}")

        return ResponseModel(message="删除成功")

    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        logger.error(f"删除报告失败: summary_id={summary_id}, error={e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"删除报告失败: {str(e)}")
