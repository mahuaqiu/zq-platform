<script lang="ts" setup>
import type {
  DailyStat,
  DailySummary,
  TestReportListItem,
} from '#/api/core/test-report';

import { computed, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  Bottom,
  Calendar,
  CircleCheckFilled,
  CircleCloseFilled,
  Minus,
  Tickets,
  Top,
  TrendCharts,
} from '@element-plus/icons-vue';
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
  formatCount,
  formatDayLabel,
  formatDayRange,
  formatDayWord,
  formatWeekday,
  getPassRateClass,
  shiftDays,
  todayStr,
} from '../utils';
import CompareBadge from './CompareBadge.vue';
import PassRateCell from './PassRateCell.vue';
import StatCard from './StatCard.vue';

defineOptions({ name: 'DailyReportView' });

const route = useRoute();
const router = useRouter();

const today = todayStr();

// 日期横条
const dayStats = ref<DailyStat[]>([]);
const selectedDate = ref((route.query.date as string) || today);
const loadingStats = ref(false);

// 当日数据
const tableData = ref<TestReportListItem[]>([]);
const total = ref(0);
const loading = ref(false);
const currentPage = ref(1);
const pageSize = ref(20);

// 当日摘要
const dailySummary = ref<Partial<DailySummary>>({});

/** 横条末尾的"明天"：状态点只到今天，未来日期不可选 */
const tomorrow = computed(() => {
  const last = dayStats.value[dayStats.value.length - 1];
  return last?.date === today ? shiftDays(today, 1) : '';
});

/** 摘要里的最近更新时间，和任务表一样标成"昨天 22:41" */
const lastUpdate = computed(() => {
  const time = dailySummary.value.lastUpdateTime;
  return time ? formatDayLabel(time, selectedDate.value) : '';
});

// ---- 摘要右侧的四张统计卡片 ----

/** 当日有执行过的用例才算有数据，否则数字都是 0，不该按"全过 / 失败"上色 */
const hasData = computed(() => (dailySummary.value.totalCases ?? 0) > 0);

/** 用例总数卡片下面的一句说明：这些用例来自几个任务 */
const totalSub = computed(() =>
  hasData.value
    ? `来自 ${dailySummary.value.taskCount ?? 0} 个任务`
    : '当日无执行',
);

/** 失败卡片：有失败标红，零失败标绿，没数据不上色 */
const failTone = computed<'danger' | 'neutral' | 'success'>(() => {
  if (!hasData.value) return 'neutral';
  return dailySummary.value.failTotal ? 'danger' : 'success';
});

const failIcon = computed(() =>
  hasData.value && !dailySummary.value.failTotal
    ? CircleCheckFilled
    : CircleCloseFilled,
);

const failSub = computed(() => {
  if (!hasData.value) return '当日无执行';
  const failTotal = dailySummary.value.failTotal ?? 0;
  const ratio = (failTotal / (dailySummary.value.totalCases || 1)) * 100;
  return failTotal ? `占全部用例的 ${ratio.toFixed(1)}%` : '全部通过';
});

/** 通过率按接口给的文本拆成数字和百分号（保留接口的小数位）；没数据显示 -- */
const passRateText = computed(() =>
  hasData.value
    ? (dailySummary.value.avgPassRate ?? '0%').replace('%', '')
    : '--',
);

const passRatePercent = computed(
  () => Number.parseFloat(passRateText.value) || 0,
);

const passRateTone = computed(() =>
  getPassRateClass(`${passRatePercent.value}%`) === 'is-success'
    ? 'success'
    : 'warning',
);

/** 较前一日 = 当日失败数 − 前一业务日失败数；上升是坏消息，标红 */
const compareChange = computed(() => dailySummary.value.comparePrevDay ?? null);

const compareTone = computed<'danger' | 'neutral' | 'success'>(() => {
  const change = compareChange.value;
  if (change === null || change === 0) return 'neutral';
  return change > 0 ? 'danger' : 'success';
});

const compareArrow = computed(() => {
  const change = compareChange.value;
  if (change === null || change === 0) return Minus;
  return change > 0 ? Top : Bottom;
});

const compareSub = computed(() => {
  const change = compareChange.value;
  if (change === null) return '前一日无数据';
  if (change === 0) return '与前一日持平';
  return change > 0 ? '比前一日多' : '比前一日少';
});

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
  } catch (error) {
    // 状态点拿不到不影响下面的任务表；错误提示由请求层统一弹出
    console.error('加载日期状态点失败:', error);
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

// 页签按 path 共用，同一个页面实例会带着新的 ?date= 回来（详情页"返回日报"），选中日期跟着路由走
watch(
  () => route.query.date,
  (date) => {
    if (route.path !== '/test-report/list') return;
    if (typeof date !== 'string' || date === selectedDate.value) return;
    selectedDate.value = date;
    currentPage.value = 1;
    loadData();
  },
);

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

/** 状态点：未选中的格子只画圆点，选中的格子带上失败数 */
function dotText(day: DailyStat): string {
  if (day.taskCount === 0) return '·';
  if (day.date !== selectedDate.value) return '●';
  return day.failTotal > 0 ? `● ${day.failTotal}败` : '● 全过';
}

onMounted(async () => {
  await loadStats();
  await loadData();
});
</script>

<template>
  <div v-loading="loadingStats" class="daily-view">
    <!-- 日期横条：最近 14 个业务日 + 禁用的明天 -->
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
        <div class="date-weekday">
          {{ day.date === today ? '今天' : formatWeekday(day.date) }}
        </div>
        <div class="date-value">{{ day.date.slice(5) }}</div>
        <div class="date-dot">{{ dotText(day) }}</div>
      </div>
      <div v-if="tomorrow" class="date-cell is-disabled">
        <div class="date-weekday">明天</div>
        <div class="date-value">{{ tomorrow.slice(5) }}</div>
        <div class="date-dot">—</div>
      </div>
    </div>

    <!-- 当日摘要：左边是业务日和任务数，右边是四张统计卡片 -->
    <div class="day-summary">
      <div class="day-summary-main">
        <div class="day-summary-title">
          {{ formatDayWord(selectedDate) }}
          <span class="day-summary-date">{{ selectedDate.slice(5) }}</span>
        </div>
        <div class="day-summary-range">
          {{ formatDayRange(selectedDate) }}
        </div>
        <div v-if="lastUpdate" class="day-summary-meta">
          <span class="meta-pill">最近更新 {{ lastUpdate }}</span>
        </div>
      </div>
      <div class="day-summary-cards">
        <StatCard
          label="用例总数"
          :value="hasData ? formatCount(dailySummary.totalCases ?? 0) : '--'"
          tone="neutral"
          :icon="Tickets"
          :sub="totalSub"
        />
        <StatCard
          label="失败用例"
          :value="hasData ? formatCount(dailySummary.failTotal ?? 0) : '--'"
          :tone="failTone"
          :icon="failIcon"
          :sub="failSub"
          :emphasized="hasData"
        />
        <StatCard
          label="平均通过率"
          :value="passRateText"
          :unit="hasData ? '%' : ''"
          :tone="hasData ? passRateTone : 'neutral'"
          :icon="TrendCharts"
          :progress="hasData ? passRatePercent : undefined"
        />
        <StatCard
          label="较前一日"
          :value="
            compareChange === null ? '--' : formatCount(Math.abs(compareChange))
          "
          :tone="compareTone"
          :arrow="compareChange === null ? undefined : compareArrow"
          :icon="Calendar"
          :sub="compareSub"
        />
      </div>
    </div>

    <!-- 当日时间线表格：后端按执行时间正序返回 -->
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
      <!-- 所有轮次执行的用例数（用例数 × 轮次），和"轮次"列一起看这个任务跑了多少 -->
      <ElTableColumn
        prop="executeTotal"
        label="执行总数"
        min-width="90"
        align="center"
      >
        <template #default="{ row }">{{ row.executeTotal }}</template>
      </ElTableColumn>
      <ElTableColumn prop="passRate" label="通过率" min-width="150">
        <template #default="{ row }">
          <PassRateCell :rate="row.passRate" />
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
          <CompareBadge :change="row.compareChange" />
        </template>
      </ElTableColumn>
      <ElTableColumn label="操作" min-width="120" align="center">
        <template #default="{ row }">
          <ElButton link type="primary" @click="handleViewDetail(row)">
            详情
          </ElButton>
          <span class="action-divider"></span>
          <ElButton link type="danger" @click="handleDelete(row)">
            删除
          </ElButton>
        </template>
      </ElTableColumn>
    </ElTable>

    <div v-if="total > pageSize" class="pagination">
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
  overflow: hidden;
  background: var(--el-bg-color);
  border-radius: 10px;
  box-shadow: var(--el-box-shadow-light);
}

/* 日期横条：通栏浅底，贴着卡片两缘 */
.date-strip {
  display: flex;
  gap: 8px;
  padding: 12px 14px;
  overflow-x: auto;
  background: var(--el-fill-color-lighter);
}

.date-cell {
  min-width: 64px;
  padding: 8px 10px;
  color: var(--el-text-color-regular);
  text-align: center;
  cursor: pointer;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 8px;
  transition: background-color 0.2s;
}

.date-cell:hover:not(.is-active):not(.is-disabled) {
  background: var(--el-fill-color);
}

.date-cell.is-empty {
  color: var(--el-text-color-placeholder);
}

/* 有失败的业务日：红字、浅红底、红边 */
.date-cell.is-fail:not(.is-active) {
  color: var(--el-color-danger);
  background: var(--el-color-danger-light-9);
  border-color: var(--el-color-danger-light-5);
}

.date-cell.is-active {
  color: var(--el-color-white);
  background: var(--el-color-primary);
  border-color: var(--el-color-primary);
  box-shadow: 0 2px 6px var(--el-color-primary-light-5);
}

.date-cell.is-disabled {
  color: var(--el-text-color-placeholder);
  cursor: not-allowed;
}

.date-cell.is-disabled .date-dot {
  color: var(--el-border-color);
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

.date-cell.is-pass .date-dot {
  color: var(--el-color-success);
}

.date-cell.is-fail .date-dot {
  color: var(--el-color-danger);
}

.date-cell.is-active .date-dot {
  color: inherit;
}

/* 摘要栏：左边业务日，右边四张统计卡片；宽度不够时卡片换到下一行 */
.day-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 16px 24px;
  align-items: center;
  justify-content: space-between;
  padding: 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.day-summary-main {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  gap: 6px;
  min-width: 240px;
}

.day-summary-title {
  font-size: 22px;
  font-weight: 600;
  line-height: 26px;
  color: var(--el-text-color-primary);
}

.day-summary-date {
  margin-left: 6px;
  font-size: 16px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--el-text-color-secondary);
}

.day-summary-range {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--el-text-color-secondary);
}

.day-summary-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 2px;
}

.meta-pill {
  padding: 1px 8px;
  font-size: 11px;
  line-height: 18px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color-light);
  border-radius: 6px;
}

.day-summary-cards {
  display: flex;
  flex: 1 1 600px;
  flex-wrap: wrap;
  gap: 12px;
}

.time-badge {
  padding: 2px 8px;
  font-size: 11px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color);
  border-radius: 4px;
}

/* 操作列"详情 | 删除"中间的竖线 */
.action-divider {
  display: inline-block;
  width: 1px;
  height: 12px;
  margin: 0 8px;
  vertical-align: middle;
  background: var(--el-border-color);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding: 8px 14px;
}
</style>
