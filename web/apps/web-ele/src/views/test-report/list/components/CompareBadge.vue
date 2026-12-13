<script lang="ts" setup>
import { formatCompareChange, getCompareClass } from '../utils';

defineOptions({ name: 'CompareBadge' });

defineProps<{
  // 同比变化：本次失败数 − 上次失败数；null 表示没有上次执行
  change: null | number;
}>();
</script>

<template>
  <span class="compare-badge" :class="getCompareClass(change)">
    {{ formatCompareChange(change) }}
  </span>
</template>

<style scoped>
/* 上升红底、下降绿底、持平灰底；没有上次执行时只留一个灰色破折号 */
.compare-badge {
  display: inline-block;
  padding: 1px 8px;
  font-size: 11px;
  line-height: 18px;
  color: var(--el-text-color-secondary);
  background: var(--el-fill-color);
  border-radius: 10px;
}

.compare-badge.is-danger {
  color: var(--el-color-danger);
  background: var(--el-color-danger-light-9);
}

.compare-badge.is-success {
  color: var(--el-color-success);
  background: var(--el-color-success-light-9);
}

.compare-badge.is-none {
  padding: 0;
  color: var(--el-text-color-placeholder);
  background: none;
}
</style>
