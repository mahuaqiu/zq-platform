<script lang="ts" setup>
import type { TestReportSummary } from '#/api/core/test-report';

import { onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';

import { ElButton, ElMessage } from 'element-plus';

import { getReportSummaryApi } from '#/api/core/test-report';

import FailTable from './components/FailTable.vue';
import RoundAnalysis from './components/RoundAnalysis.vue';
import StatsCards from './components/StatsCards.vue';
import StepDistribution from './components/StepDistribution.vue';

defineOptions({ name: 'TestReportDetailPage' });

const route = useRoute();
const router = useRouter();

// 数据
const summary = ref<null | TestReportSummary>(null);
const loading = ref(false);

// 从路由获取 taskId
const taskId = route.params.task_id as string;

// 格式化执行时间
function formatExecuteTime(time: null | string) {
  if (!time) return '--';
  const date = new Date(time);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')} ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

// 加载数据
async function loadData() {
  if (!taskId) return;

  loading.value = true;
  try {
    summary.value = await getReportSummaryApi(taskId);
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('加载数据失败:', error);
  } finally {
    loading.value = false;
  }
}

// 返回日报（带日期参数回跳当天）
function handleBack() {
  const date = route.query.date as string | undefined;
  router.push({
    path: '/test-report/list',
    query: date ? { tab: 'daily', date } : { tab: 'daily' },
  });
}

// 导出报告（暂未实现）
function handleExport() {
  ElMessage.info('导出功能开发中...');
}

// 初始加载
onMounted(() => {
  loadData();
});
</script>

<template>
  <Page auto-content-height>
    <div class="detail-page" v-loading="loading">
      <!-- 顶部信息区 -->
      <div class="detail-header">
        <div class="header-info">
          <span class="header-title"
            >任务名称：{{ summary?.taskName ?? '--' }}</span
          >
          <span class="header-time"
            >执行时间：{{
              formatExecuteTime(summary?.executeTime ?? null)
            }}</span
          >
        </div>
        <div class="header-actions">
          <ElButton class="btn-export" @click="handleExport">导出报告</ElButton>
          <ElButton class="btn-back" @click="handleBack">返回列表</ElButton>
        </div>
      </div>

      <!-- 统计卡片 -->
      <StatsCards :summary="summary" :loading="loading" />

      <!-- AI 分析区 -->
      <div class="ai-analysis">
        <div class="ai-title">
          AI 分析结论
          <span
            v-if="summary?.analysisStatus === 'done'"
            class="ai-badge is-done"
            >分析完成</span
          >
          <span
            v-else-if="summary?.analysisStatus === 'pending'"
            class="ai-badge is-pending"
            >分析中</span
          >
          <span v-else class="ai-badge is-none">未触发</span>
        </div>
        <div class="ai-content">
          <p v-if="summary?.aiAnalysis">{{ summary.aiAnalysis }}</p>
          <p v-else class="ai-pending">
            等待 AI 分析任务执行...（可配置定时任务触发分析）
          </p>
          <p class="ai-hint" v-if="!summary?.aiAnalysis">
            分析内容将包括：失败原因归类、可能的根因建议、需要关注的用例列表
          </p>
        </div>
      </div>

      <!-- 轮次分析 -->
      <RoundAnalysis :round-stats="summary?.roundStats ?? null" />

      <!-- 失败步骤分布 -->
      <StepDistribution
        :step-distribution="summary?.stepDistribution ?? null"
      />

      <!-- 失败记录表格 -->
      <FailTable :task-id="taskId" />
    </div>
  </Page>
</template>

<style scoped>
.detail-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: auto;
  background: var(--el-fill-color-light);
}

.detail-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 24px;
  background: var(--el-bg-color);
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.header-info {
  display: flex;
  gap: 12px;
  align-items: center;
}

.header-title {
  font-size: 20px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.header-time {
  font-size: 14px;
  color: var(--el-text-color-secondary);
}

.header-actions {
  display: flex;
  gap: 8px;
}

/* 导出报告按钮 */
.btn-export {
  color: var(--el-color-primary);
  background: var(--el-bg-color);
  border: 1px solid var(--el-color-primary);
}

/* 返回日报按钮 - 浅灰背景 */
.btn-back {
  color: var(--el-text-color-regular);
  background: var(--el-fill-color-light);
  border: 1px solid var(--el-border-color);
}

/* AI 分析区 */
.ai-analysis {
  padding: 24px;
  margin: 16px;
  background: var(--el-bg-color);
  border-radius: 12px;
  box-shadow: var(--el-box-shadow-light);
}

.ai-title {
  margin-bottom: 12px;
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.ai-badge {
  padding: 1px 8px;
  margin-left: 8px;
  font-size: 11px;
  font-weight: 400;
  border-radius: 4px;
}

.ai-badge.is-done {
  color: var(--el-color-success);
  background: var(--el-color-success-light-9);
}

.ai-badge.is-pending {
  color: var(--el-color-warning);
  background: var(--el-color-warning-light-9);
}

.ai-badge.is-none {
  color: var(--el-text-color-secondary);
  background: var(--el-fill-color);
}

.ai-content {
  padding: 16px;
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
  border: 1px solid var(--el-color-primary-light-7);
  border-radius: 8px;
}

.ai-content p {
  margin: 0;
}

.ai-pending {
  color: var(--el-text-color-secondary);
}

.ai-hint {
  margin-top: 8px !important;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
