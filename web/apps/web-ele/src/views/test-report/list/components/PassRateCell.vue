<script lang="ts" setup>
import { computed } from 'vue';

import { getPassRateClass } from '../utils';

defineOptions({ name: 'PassRateCell' });

const props = defineProps<{
  // 通过率文本，如 87.5%
  rate: string;
}>();

/** 进度条宽度：限制在 0 ~ 100，解析不出来按 0 */
const width = computed(
  () => `${Math.min(100, Number.parseFloat(props.rate) || 0)}%`,
);
</script>

<template>
  <div class="rate-cell">
    <div class="rate-bar">
      <div
        class="rate-bar-inner"
        :class="getPassRateClass(rate)"
        :style="{ width }"
      ></div>
    </div>
    <span :class="getPassRateClass(rate)">{{ rate }}</span>
  </div>
</template>

<style scoped>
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
  font-weight: 600;
  color: var(--el-color-success);
}

.rate-cell .is-warning {
  font-weight: 600;
  color: var(--el-color-warning);
}
</style>
