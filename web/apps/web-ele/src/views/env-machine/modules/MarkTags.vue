<script lang="ts" setup>
import { computed } from 'vue';

import { ElTooltip } from 'element-plus';

import { getTagColor, getTagConfig, splitMarks } from './common';

/**
 * 设备标签卡片：每个标签一张带颜色的小卡片，颜色按标签前缀（平台类型）区分
 * - 超过 max 张时只直接展示前面的，其余收进「+N」，悬浮查看
 * - 传入 extraMessage 时，扩展信息里没有对应配置的标签显示成灰色虚线卡片
 * - 传入 conflictTags 时，其中的标签显示成红色卡片（同一标签出现在多个配置里，需要处理）
 */
const props = withDefaults(
  defineProps<{
    /** 出现在多个配置 key 里的标签 */
    conflictTags?: string[];
    extraMessage?: null | Record<string, any>;
    /** 标签串，多个标签用逗号分隔 */
    mark?: null | string;
    /** 直接展示的卡片数上限，「+N」自身也算一张；0 表示全部展示 */
    max?: number;
  }>(),
  {
    conflictTags: () => [],
    extraMessage: undefined,
    mark: '',
    max: 4,
  },
);

/** 扩展信息里没有对应配置的标签：灰色虚线，与「已配置」区分开 */
const MISSING_COLOR = {
  bg: '#fafafa',
  fg: '#8c8c8c',
  border: '#d9d9d9',
};

/** 出现在多个配置 key 里的标签：红色，保存前需要处理 */
const CONFLICT_COLOR = {
  bg: '#fff1f0',
  fg: '#cf1322',
  border: '#ffa39e',
};

const MISSING_TITLE = '扩展信息中没有该标签的配置';
const CONFLICT_TITLE = '该标签出现在多个配置里，同一标签只能保留一份配置';

interface TagChip {
  conflict: boolean;
  key: string;
  missing: boolean;
  style: Record<string, string>;
  tag: string;
  title?: string;
}

const chips = computed<TagChip[]>(() =>
  splitMarks(props.mark).map((tag, index) => {
    const conflict = props.conflictTags.includes(tag);
    // extraMessage 未传时不判断配置覆盖
    const missing =
      !conflict &&
      props.extraMessage !== undefined &&
      getTagConfig(props.extraMessage, tag) === null;
    const color = conflict
      ? CONFLICT_COLOR
      : missing
        ? MISSING_COLOR
        : getTagColor(tag);
    return {
      tag,
      key: `${tag}-${index}`,
      conflict,
      missing,
      title: conflict ? CONFLICT_TITLE : missing ? MISSING_TITLE : undefined,
      style: {
        color: color.fg,
        background: color.bg,
        border: `1px ${missing ? 'dashed' : 'solid'} ${color.border}`,
      },
    };
  }),
);

// 超出上限时「+N」占最后一个位置：折叠后的卡片总数不变，行高不会因为它多出一行
const visibleCount = computed(() => {
  if (props.max <= 0 || chips.value.length <= props.max) {
    return chips.value.length;
  }
  return props.max - 1;
});

const visibleChips = computed(() => chips.value.slice(0, visibleCount.value));

const hiddenChips = computed(() => chips.value.slice(visibleCount.value));
</script>

<template>
  <span class="env-tags">
    <span
      v-for="chip in visibleChips"
      :key="chip.key"
      class="env-tag"
      :style="chip.style"
      :title="chip.title"
    >
      {{ chip.tag }}
    </span>
    <ElTooltip
      v-if="hiddenChips.length > 0"
      effect="light"
      placement="top"
      popper-class="env-tag-more-tip"
    >
      <span class="env-tag env-tag--more">+{{ hiddenChips.length }}</span>
      <template #content>
        <span class="env-tags">
          <span
            v-for="chip in hiddenChips"
            :key="chip.key"
            class="env-tag"
            :style="chip.style"
          >
            {{ chip.tag }}
          </span>
        </span>
      </template>
    </ElTooltip>
  </span>
</template>

<!-- 卡片样式全局生效：悬浮提示里的卡片挂在 body 下，scoped 样式够不到 -->
<style>
.env-tags {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
  max-width: 100%;
  vertical-align: middle;
}

.env-tag {
  display: inline-block;
  max-width: 100%;
  padding: 0 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 12px;
  line-height: 22px;
  white-space: nowrap;
  border-radius: 4px;
}

.env-tag--more {
  color: #1890ff;
  background: #fff;
  border: 1px dashed #91caff;
}

.el-popper.env-tag-more-tip .env-tags {
  display: flex;
}
</style>
