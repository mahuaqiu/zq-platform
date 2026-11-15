<!-- apps/web-ele/src/views/scenario/components/TypeGroupMenu.vue -->
<!-- 卡片类型标签点击弹出的归类分组菜单：分组标题 + 类型项，当前类型所在组禁选。 -->
<script setup lang="ts">
import { computed } from 'vue';

import { ElPopover } from 'element-plus';

import {
  groupOf,
  isVerifyType,
  TYPE_GROUPS,
  TYPE_NAMES,
} from './scenarioTypes';

const props = defineProps<{
  /** 当前有效类型（verify 步骤传其 sub），所在分组禁选 */
  current: string;
}>();
const emit = defineEmits<{ pick: [type: string] }>();

const disabledKey = computed(() => groupOf(props.current)?.key ?? '');

function onClick(type: string, groupKey: string) {
  if (groupKey === disabledKey.value) return;
  emit('pick', type);
}
</script>

<template>
  <ElPopover
    trigger="click"
    placement="bottom-start"
    :width="200"
    :show-arrow="false"
    popper-style="padding: 6px"
  >
    <template #reference>
      <!-- click.stop：避免冒泡触发卡片的打开抽屉 -->
      <span class="tg-trigger" @click.stop>
        <slot></slot>
      </span>
    </template>
    <div class="tg-list">
      <template v-for="g in TYPE_GROUPS" :key="g.key">
        <div class="tg-group">{{ g.label }}</div>
        <div
          v-for="t in g.types"
          :key="t"
          class="tg-item"
          :class="{ dis: g.key === disabledKey }"
          @click="onClick(t, g.key)"
        >
          <span>{{ TYPE_NAMES[t] || t }}</span>
          <span v-if="isVerifyType(t)" class="tg-flag">⚑</span>
        </div>
      </template>
    </div>
  </ElPopover>
</template>

<style scoped>
.tg-trigger {
  display: inline-flex;
  cursor: pointer;
}

/* 分组菜单视觉对齐原型 .pop / .pg / .pi */
.tg-list {
  max-height: 60vh;
  overflow-y: auto;
}

.tg-group {
  padding: 8px 12px 3px;
  font-size: 11px;
  letter-spacing: 0.5px;
  color: #c0c4cc;
  user-select: none;
}

.tg-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  border-radius: 4px;
  font-size: 13px;
  color: #606266;
  cursor: pointer;
  white-space: nowrap;
}

.tg-item:hover {
  background: #ecf5ff;
  color: #409eff;
}

.tg-item.dis {
  color: #c0c4cc;
  cursor: not-allowed;
}

.tg-item.dis:hover {
  background: none;
  color: #c0c4cc;
}

.tg-flag {
  color: #e6a23c;
  font-size: 11px;
}
</style>
