<script lang="ts" setup>
import type { TestReportSummary } from '#/api/core/test-report';

import { computed } from 'vue';

import { ElCard } from 'element-plus';

const props = defineProps<{
  loading?: boolean;
  summary: null | TestReportSummary;
}>();

// 格式化同比变化
const compareDisplay = computed(() => {
  if (!props.summary) return { text: '--', sub: '', cls: 'stat-gray' };
  const change = props.summary.compareChange;
  if (change === null) return { text: '--', sub: '首次执行', cls: 'stat-gray' };
  const text =
    change > 0 ? `↑${change}` : change < 0 ? `↓${Math.abs(change)}` : '→0';
  const sub =
    props.summary.lastFailTotal === null
      ? ''
      : `上次失败${props.summary.lastFailTotal}个`;
  const cls = change > 0 ? 'stat-red' : change < 0 ? 'stat-green' : 'stat-gray';
  return { text, sub, cls };
});
</script>

<template>
  <div class="stats-cards" v-loading="loading">
    <ElCard class="stats-card">
      <div class="stats-label">用例总数</div>
      <div class="stats-value stat-blue">{{ summary?.totalCases ?? '--' }}</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">执行总数</div>
      <div class="stats-value stat-blue">
        {{ summary?.executeTotal ?? '--' }}
      </div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">通过率</div>
      <div class="stats-value stat-green">{{ summary?.passRate ?? '--' }}</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">成功总数</div>
      <div class="stats-value stat-green">{{ summary?.passTotal ?? '--' }}</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">失败总数</div>
      <div class="stats-value stat-red">{{ summary?.failTotal ?? '--' }}</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">同比上次执行</div>
      <div class="stats-value" :class="compareDisplay.cls">
        {{ compareDisplay.text }}
      </div>
      <div class="stats-sub" v-if="compareDisplay.sub">
        {{ compareDisplay.sub }}
      </div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">每轮都失败</div>
      <div class="stats-value stat-orange">
        {{ summary?.failAlways ?? '--' }}
      </div>
      <div class="stats-sub">重点关注</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">不稳定用例</div>
      <div class="stats-value stat-blue">
        {{ summary?.failUnstable ?? '--' }}
      </div>
      <div class="stats-sub">重试后通过</div>
    </ElCard>
  </div>
</template>

<style scoped>
.stats-cards {
  display: flex;
  gap: 16px;
  padding: 16px;
  background: var(--el-bg-color);
}

.stats-card {
  flex: 1;
  text-align: center;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;
  box-shadow: var(--el-box-shadow-light);
}

.stats-card :deep(.el-card__body) {
  padding: 20px;
}

.stats-value {
  font-size: 32px;
  font-weight: 600;
}

.stats-label {
  margin-top: 4px;
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.stats-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}

.stat-blue {
  color: var(--el-color-primary);
}

.stat-green {
  color: var(--el-color-success);
}

.stat-red {
  color: var(--el-color-danger);
}

.stat-orange {
  color: var(--el-color-warning);
}

.stat-gray {
  color: var(--el-text-color-secondary);
}
</style>
