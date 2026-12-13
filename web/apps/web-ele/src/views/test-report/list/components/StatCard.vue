<script lang="ts" setup>
import type { Component } from 'vue';

import { computed } from 'vue';

import { ElIcon } from 'element-plus';

defineOptions({ name: 'StatCard' });

const props = withDefaults(
  defineProps<{
    // 数值前的方向箭头（上升 / 下降 / 持平）
    arrow?: Component;
    // 需要一眼先看到的卡片：整卡浅色底
    emphasized?: boolean;
    // 左侧的图标
    icon?: Component;
    // 数值上方的说明
    label: string;
    // 0 ~ 100，有值时在数字下面画一条进度条
    progress?: number;
    // 数值下方的补充说明
    sub?: string;
    // 语义色调：决定数字、图标和强调底色
    tone: 'danger' | 'neutral' | 'primary' | 'success' | 'warning';
    // 数值后面的单位，如 %
    unit?: string;
    // 主数值（已格式化）
    value: string;
  }>(),
  {
    arrow: undefined,
    icon: undefined,
    unit: '',
    sub: '',
    progress: undefined,
    emphasized: false,
  },
);

const barWidth = computed(
  () => `${Math.min(100, Math.max(0, props.progress ?? 0))}%`,
);
</script>

<template>
  <div
    class="stat-card"
    :class="[`is-${tone}`, { 'is-emphasized': emphasized }]"
  >
    <span v-if="icon" class="stat-card-icon">
      <ElIcon :size="20"><component :is="icon" /></ElIcon>
    </span>
    <div class="stat-card-body">
      <div class="stat-card-label">{{ label }}</div>
      <div class="stat-card-value">
        <ElIcon v-if="arrow" class="stat-card-arrow" :size="18">
          <component :is="arrow" />
        </ElIcon>
        <span>{{ value }}</span>
        <span v-if="unit" class="stat-card-unit">{{ unit }}</span>
      </div>
      <div class="stat-card-foot">
        <div v-if="progress !== undefined" class="stat-card-bar">
          <div class="stat-card-bar-inner" :style="{ width: barWidth }"></div>
        </div>
        <template v-else-if="sub">{{ sub }}</template>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 每张卡片只有一组语义色：数字、图标、强调底色都从它取 */
.stat-card {
  --stat-color: var(--el-text-color-primary);
  --stat-fill: var(--el-fill-color);
  --stat-border: var(--el-border-color-lighter);

  display: flex;
  flex: 1 1 180px;
  gap: 14px;
  align-items: flex-start;
  min-width: 180px;
  padding: 14px 18px 13px;
  background: var(--el-bg-color);
  border: 1px solid var(--stat-border);
  border-radius: 12px;
  transition:
    background-color 0.2s,
    border-color 0.2s;
}

.stat-card.is-primary {
  --stat-color: var(--el-color-primary);
  --stat-fill: var(--el-color-primary-light-9);
  --stat-border: var(--el-color-primary-light-7);
}

.stat-card.is-success {
  --stat-color: var(--el-color-success);
  --stat-fill: var(--el-color-success-light-9);
  --stat-border: var(--el-color-success-light-7);
}

.stat-card.is-warning {
  --stat-color: var(--el-color-warning);
  --stat-fill: var(--el-color-warning-light-9);
  --stat-border: var(--el-color-warning-light-7);
}

.stat-card.is-danger {
  --stat-color: var(--el-color-danger);
  --stat-fill: var(--el-color-danger-light-9);
  --stat-border: var(--el-color-danger-light-7);
}

.stat-card.is-emphasized {
  background: var(--stat-fill);
  border-color: var(--stat-border);
}

.stat-card-icon {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  margin-top: 3px;
  color: var(--stat-color);
  background: var(--stat-fill);
  border-radius: 10px;
}

.stat-card.is-emphasized .stat-card-icon {
  background: var(--el-bg-color);
}

.stat-card-body {
  flex: 1;
  min-width: 0;
}

.stat-card-label {
  font-size: 13px;
  line-height: 18px;
  color: var(--el-text-color-secondary);
}

.stat-card-value {
  display: flex;
  gap: 3px;
  align-items: center;
  margin-top: 2px;
  font-size: 28px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 34px;
  color: var(--stat-color);
}

.stat-card-arrow {
  flex-shrink: 0;
}

.stat-card-unit {
  font-size: 15px;
  font-weight: 500;
}

.stat-card-foot {
  min-height: 15px;
  margin-top: 6px;
  font-size: 11px;
  line-height: 15px;
  color: var(--el-text-color-secondary);
}

.stat-card-bar {
  height: 6px;
  margin-top: 4px;
  overflow: hidden;
  background: var(--el-fill-color);
  border-radius: 99px;
}

/* 强调卡的进度条底色换成白色，放在浅色底上才看得清 */
.stat-card.is-emphasized .stat-card-bar {
  background: var(--el-bg-color);
}

.stat-card-bar-inner {
  height: 100%;
  background: var(--stat-color);
  border-radius: 99px;
  transition: width 0.4s ease;
}
</style>
