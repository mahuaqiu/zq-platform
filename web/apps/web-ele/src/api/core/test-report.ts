import { requestClient } from '#/api/request';

/**
 * 测试报告类型定义
 */

// 轮次统计项
export interface RoundStatItem {
  round: number;
  failCount: number;
}

// 失败步骤分布项
export interface StepDistributionItem {
  step: string;
  count: number;
}

// 报告列表项
export interface TestReportListItem {
  id: string;
  taskProjectID: string;
  taskName: string;
  executeTime: null | string;
  totalCases: number;
  executeTotal: number;
  failTotal: number;
  passTotal: number;
  passRate: string;
  compareChange: null | number;
  rounds?: null | number;
}

// 日报摘要
export interface DailySummary {
  taskCount: number;
  totalCases: number;
  failTotal: number;
  avgPassRate: string;
  comparePrevDay: null | number;
  lastUpdateTime: null | string;
}

// 每日状态点
export interface DailyStat {
  date: string;
  taskCount: number;
  totalCases: number;
  failTotal: number;
  hasFail: boolean;
}

// 报告列表响应（日报模式附带摘要）
export interface ReportListResponse {
  items: TestReportListItem[];
  total: number;
  dailySummary?: DailySummary;
}

// 明细分类计数
export interface DetailCounts {
  all: number;
  finalFail: number;
  alwaysFail: number;
  unstable: number;
}

// 报告汇总
export interface TestReportSummary {
  id: string;
  taskProjectID: string;
  taskName: string;
  totalCases: number;
  executeTotal: number;
  failTotal: number;
  passTotal: number;
  passRate: string;
  compareChange: null | number;
  lastFailTotal: null | number;
  roundStats: null | RoundStatItem[];
  failAlways: null | number;
  failUnstable: null | number;
  stepDistribution: null | StepDistributionItem[];
  aiAnalysis: null | string;
  analysisStatus: null | string;
  executeTime: null | string;
}

// 报告明细
export interface TestReportDetail {
  id: string;
  taskProjectID: string;
  taskName: string;
  caseName: string;
  caseFailStep: string;
  caseFailLog: string;
  round: number;
  testcaseBlockID: null | string;
  logUrl: null | string;
  failTime: null | string;
  createTime: string;
}

// 分页响应
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
}

// 明细分页响应（附带分类计数）
export interface ReportDetailPage {
  items: TestReportDetail[];
  total: number;
  counts?: DetailCounts;
}

const BASE_URL = '/api/core/test-report';

/**
 * 获取报告列表（businessDate: 业务日 YYYY-MM-DD，窗口 [D-1 15:00, D 15:00)）
 */
export async function getReportListApi(params: {
  businessDate?: string;
  page?: number;
  pageSize?: number;
  taskName?: string;
}): Promise<ReportListResponse> {
  return requestClient.get(BASE_URL, { params });
}

/**
 * 获取最近 N 个业务日状态点（日期横条）
 */
export async function getDailyStatsApi(
  days = 14,
): Promise<{ items: DailyStat[] }> {
  return requestClient.get(`${BASE_URL}/daily-stats`, { params: { days } });
}

/**
 * 获取报告汇总
 */
export async function getReportSummaryApi(
  taskId: string,
): Promise<TestReportSummary> {
  return requestClient.get(`${BASE_URL}/summary/${taskId}`);
}

/**
 * 获取报告明细（附分类计数）
 * @param taskId 任务执行ID
 * @param category 分类筛选: all/final_fail/always_fail/unstable
 */
export async function getReportDetailApi(
  taskId: string,
  category?: string,
): Promise<ReportDetailPage> {
  return requestClient.get(`${BASE_URL}/detail/${taskId}`, {
    params: category ? { category } : undefined,
  });
}

/**
 * 获取用例日志地址
 */
export async function getCaseLogApi(
  taskId: string,
  caseName: string,
): Promise<{ logUrl: null | string }> {
  return requestClient.get(
    `${BASE_URL}/log/${taskId}/${encodeURIComponent(caseName)}`,
  );
}

/**
 * 删除报告
 */
export async function deleteReportApi(summaryId: string): Promise<void> {
  return requestClient.delete(`${BASE_URL}/${summaryId}`);
}
