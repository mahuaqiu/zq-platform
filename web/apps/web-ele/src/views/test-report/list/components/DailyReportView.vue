<script lang="ts" setup>
import type { DailyStat, TestReportListItem } from '#/api/core/test-report';

import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  ElButton,
  ElEmpty,
  ElMessage,
  ElMessageBox,
  ElPagination,
  ElTable,
  ElTableColumn,
  ElTag,
} from 'element-plus';

import {
  deleteReportApi,
  getDailyStatsApi,
  getReportListApi,
} from '#/api/core/test-report';

import {
  formatCompareChange,
  formatDayLabel,
  getCompareClass,
  getPassRateClass,
  todayStr,
} from '../utils';

defineOptions({ name: 'DailyReportView' });

const route = useRoute();
const router = useRouter();

// 日期横条
const dayStats = ref<DailyStat[]>([]);
const selectedDate = ref((route.query.date as string) || todayStr());
const loadingStats = ref(false);

// 当日数据
const tableData = ref<TestReportListItem[]>([]);
const total = ref(0);
const loading = ref(false);
const currentPage = ref(1);
const pageSize = ref(20);

// 当日摘要
const dailySummary = ref<{
  avgPassRate?: string;
  comparePrevDay?: null | number;
  failTotal?: number;
  lastUpdateTime?: null | string;
  taskCount?: number;
  totalCases?: number;
}>({});

/** 业务日窗口文案：[D-1 15:00 → D 15:00] */
const rangeText = computed(() => {
  const [y, m, d] = selectedDate.value.split('-').map(Number);
  const start = new Date(y || 1970, (m || 1) - 1, d || 1);
  start.setDate(start.getDate() - 1);
  const pad = (n: number) => String(n).padStart(2, '0');
  const startStr = `${start.getFullYear()}-${pad(start.getMonth() + 1)}-${pad(start.getDate())}`;
  return `${startStr} 15:00 → ${selectedDate.value} 15:00`;
});

function weekdayCN(date: string): string {
  const names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const [y, m, d] = date.split('-').map(Number);
  return names[new Date(y || 1970, (m || 1) - 1, d || 1).getDay()] ?? '';
}

async function loadStats() {
  loadingStats.value = true;
  try {
    const res = await getDailyStatsApi(14);
    dayStats.value = res.items || [];
    // 无路由参数时，默认选服务端返回的最后一天（即今天所在业务日）
    if (!route.query.date && dayStats.value.length > 0) {
      const last = dayStats.value[dayStats.value.length - 1];
      if (last) selectedDate.value = last.date;
    }
  } finally {
    loadingStats.value = false;
  }
}

async function loadData() {
  loading.value = true;
  try {
    const res = await getReportListApi({
      businessDate: selectedDate.value,
      page: currentPage.value,
      pageSize: pageSize.value,
    });
    tableData.value = res.items || [];
    total.value = res.total || 0;
    dailySummary.value = res.dailySummary || {};
  } finally {
    loading.value = false;
  }
}

function handleSelectDate(date: string) {
  if (selectedDate.value === date) return;
  selectedDate.value = date;
  currentPage.value = 1;
  router.replace({ query: { ...route.query, date, tab: 'daily' } });
  loadData();
}

function handlePageChange(page: number) {
  currentPage.value = page;
  loadData();
}

function handleViewDetail(row: TestReportListItem) {
  router.push(
    `/test-report/detail/${row.taskProjectID}?date=${selectedDate.value}`,
  );
}

async function handleDelete(row: TestReportListItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除报告「${row.taskName}」吗？删除后将无法恢复。`,
      '删除确认',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' },
    );
    await deleteReportApi(row.id);
    ElMessage.success('删除成功');
    await Promise.all([loadStats(), loadData()]);
  } catch (error) {
    if (error !== 'cancel') console.error('删除失败:', error);
  }
}

function compareText(v: null | number | undefined): string {
  if (v === null || v === undefined) return '--';
  if (v > 0) return `↑ ${v}`;
  if (v < 0) return `↓ ${Math.abs(v)}`;
  return '→ 0';
}

const compareClass = computed(() => {
  const v = dailySummary.value.comparePrevDay;
  if (v === null || v === undefined) return 'is-muted';
  if (v > 0) return 'is-danger';
  if (v < 0) return 'is-success';
  return 'is-muted';
});

onMounted(async () => {
  await loadStats();
  await loadData();
});
</script>

<template>
  <div class="daily-view" v-loading="loadingStats">
    <!-- 日期横条 -->
    <div class="date-strip">
      <div
        v-for="day in dayStats"
        :key="day.date"
        class="date-cell"
        :class="{
          'is-active': day.date === selectedDate,
          'is-fail': day.hasFail,
          'is-pass': !day.hasFail && day.taskCount > 0,
          'is-empty': day.taskCount === 0,
        }"
        @click="handleSelectDate(day.date)"
      >
        <div class="date-weekday">{{ weekdayCN(day.date) }}</div>
        <div class="date-value">
          {{ day.date === todayStr() ? '今天' : day.date.slice(5) }}
        </div>
        <div class="date-dot">
          {{
            day.taskCount === 0
              ? '—'
              : day.failTotal > 0
                ? `● ${day.failTotal}败`
                : '● 全过'
          }}
        </div>
      </div>
    </div>

    <!-- 当日摘要 -->
    <div class="day-summary">
      <div class="day-summary-title">
        {{ selectedDate === todayStr() ? '今天' : selectedDate }}
        <span class="day-summary-range">（{{ rangeText }}）</span>
      </div>
      <div class="day-summary-stats">
        <div class="stat">
          <span class="stat-label">任务执行</span>
          <span class="stat-value">{{ dailySummary?.taskCount ?? 0 }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">用例总数</span>
          <span class="stat-value">{{ dailySummary?.totalCases ?? 0 }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">失败用例</span>
          <span class="stat-value is-danger">{{
            dailySummary?.failTotal ?? 0
          }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">平均通过率</span>
          <span class="stat-value is-success">{{
            dailySummary?.avgPassRate ?? '0%'
          }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">较前一日</span>
          <span class="stat-value" :class="compareClass">{{
            compareText(dailySummary?.comparePrevDay)
          }}</span>
        </div>
      </div>
    </div>

    <!-- 当日时间线表格 -->
    <ElEmpty
      v-if="!loading && tableData.length === 0"
      description="该日无任务执行"
    />
    <ElTable v-else :data="tableData" v-loading="loading" class="report-table">
      <ElTableColumn label="执行时间" min-width="120">
        <template #default="{ row }">
          <span class="time-badge">{{
            formatDayLabel(row.executeTime, selectedDate)
          }}</span>
        </template>
      </ElTableColumn>
      <ElTableColumn
        prop="taskName"
        label="任务名称"
        min-width="200"
        show-overflow-tooltip
      />
      <ElTableColumn prop="passRate" label="通过率" min-width="150">
        <template #default="{ row }">
          <div class="rate-cell">
            <div class="rate-bar">
              <div
                class="rate-bar-inner"
                :class="getPassRateClass(row.passRate)"
                :style="{
                  width: `${Math.min(100, Number.parseFloat(row.passRate) || 0)}%`,
                }"
              ></div>
            </div>
            <span :class="getPassRateClass(row.passRate)">{{
              row.passRate
            }}</span>
          </div>
        </template>
      </ElTableColumn>
      <ElTableColumn
        prop="failTotal"
        label="失败"
        min-width="90"
        align="center"
      >
        <template #default="{ row }">
          <ElTag :type="row.failTotal > 0 ? 'danger' : 'success'" size="small">
            {{ row.failTotal }}
          </ElTag>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="rounds" label="轮次" min-width="70" align="center">
        <template #default="{ row }">{{ row.rounds ?? '--' }}</template>
      </ElTableColumn>
      <ElTableColumn
        prop="compareChange"
        label="同比"
        min-width="90"
        align="center"
      >
        <template #default="{ row }">
          <span class="compare" :class="getCompareClass(row.compareChange)">
            {{ formatCompareChange(row.compareChange) }}
          </span>
        </template>
      </ElTableColumn>
      <ElTableColumn label="操作" min-width="120" align="center">
        <template #default="{ row }">
          <ElButton link type="primary" @click="handleViewDetail(row)">
            详情
          </ElButton>
          <ElButton link type="danger" @click="handleDelete(row)">
            删除
          </ElButton>
        </template>
      </ElTableColumn>
    </ElTable>

    <div class="pagination" v-if="total > pageSize">
      <ElPagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50]"
        layout="total, prev, pager, next"
        @current-change="handlePageChange"
      />
    </div>
  </div>
</template>

<style scoped>
.daily-view {
  padding: 16px 20px;
  background: var(--el-bg-color);
  border-radius: 10px;
  box-shadow: var(--el-box-shadow-light);
}

.date-strip {
  display: flex;
  gap: 8px;
  padding: 10px 12px;
  overflow-x: auto;
  background: var(--el-fill-color-lighter);
  border-radius: 8px;
}

.date-cell {
  min-width: 72px;
  padding: 8px 10px;
  text-align: center;
  cursor: pointer;
  color: var(--el-text-color-regular);
  background: transparent;
  border-radius: 8px;
  transition: background-color 0.2s;
}

.date-cell.is-active {
  color: var(--el-color-white);
  background: var(--el-color-primary);
  box-shadow: 0 2px 6px var(--el-color-primary-light-5);
}

.date-cell.is-fail:not(.is-active) {
  background: var(--el-color-danger-light-9);
}

.date-cell.is-fail:not(.is-active) .date-value {
  color: var(--el-color-danger);
}

.date-cell.is-fail .date-dot {
  color: var(--el-color-danger);
}

.date-cell.is-pass .date-dot {
  color: var(--el-color-success);
}

.date-cell.is-empty {
  color: var(--el-text-color-placeholder);
}

.date-cell.is-active .date-dot {
  color: inherit;
}

.date-weekday {
  font-size: 10px;
  opacity: 0.8;
}

.date-value {
  font-size: 14px;
  font-weight: 600;
}

.date-dot {
  margin-top: 3px;
  font-size: 10px;
}

.day-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  padding: 14px 4px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.day-summary-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.day-summary-range {
  font-size: 11px;
  font-weight: 400;
  color: var(--el-text-color-secondary);
}

.day-summary-stats {
  display: flex;
  gap: 20px;
}

.stat {
  text-align: right;
}

.stat-label {
  display: block;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}

.stat-value {
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.stat-value.is-danger {
  color: var(--el-color-danger);
}

.stat-value.is-success {
  color: var(--el-color-success);
}

.stat-value.is-muted {
  color: var(--el-text-color-secondary);
}

.time-badge {
  padding: 2px 8px;
  font-size: 11px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color);
  border-radius: 4px;
}

.rate-cell {
  display: flex;
  gap: 6px;
  align-items: center;
}

.rate-bar {
  width: 64px;
  height: 6px;
  overflow: hidden;
  background: var(--el-fill-color);
  border-radius: 99px;
}

.rate-bar-inner {
  height: 100%;
  border-radius: 99px;
}

.rate-bar-inner.is-success {
  background: var(--el-color-success);
}

.rate-bar-inner.is-warning {
  background: var(--el-color-warning);
}

.rate-cell .is-success {
  color: var(--el-color-success);
  font-weight: 600;
}

.rate-cell .is-warning {
  color: var(--el-color-warning);
  font-weight: 600;
}

.compare.is-danger {
  color: var(--el-color-danger);
}

.compare.is-success {
  color: var(--el-color-success);
}

.compare.is-muted {
  color: var(--el-text-color-secondary);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
