<!--
  apps/web-ele/src/views/scenario/components/AtomPalette.vue
  原子AW面板：分组折叠 + 搜索 + 卡片项（原生拖拽，drop 方读 dataTransfer text/plain = code）。
  编辑器右侧面板与插入AW弹窗左侧列表共用。
-->
<script setup lang="ts">
import { ref } from 'vue';

import { useAtomActions } from '../composables/useAtomActions';

const { state, load, enabledGroups } = useAtomActions();
const keyword = ref('');
const collapsed = ref<Set<string>>(new Set());

function toggle(key: string) {
  const next = new Set(collapsed.value);
  if (next.has(key)) {
    next.delete(key);
  } else {
    next.add(key);
  }
  collapsed.value = next;
}

function match(name: string, code: string) {
  const k = keyword.value.trim().toLowerCase();
  return !k || name.toLowerCase().includes(k) || code.toLowerCase().includes(k);
}

load();
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <div class="shrink-0 border-b border-gray-100 px-3 pb-2 pt-3">
      <div class="mb-2 flex items-center gap-2 text-[13.5px] font-semibold">
        🧩 原子AW
        <span class="rounded bg-gray-100 px-1.5 py-0.5 text-[10.5px] text-gray-400">
          {{ enabledGroups.reduce((n, g) => n + g.actions.length, 0) }}
        </span>
      </div>
      <input
        v-model="keyword"
        placeholder="搜索方法 / code…"
        class="h-7 w-full rounded-md border border-gray-200 px-2 text-[12.5px] outline-none focus:border-blue-400"
      />
    </div>
    <div class="min-h-0 flex-1 overflow-y-auto px-2 py-2">
      <div v-for="g in enabledGroups" :key="g.key" class="mb-1">
        <div
          class="flex cursor-pointer select-none items-center gap-1.5 px-1.5 py-1.5 text-[12.5px] font-semibold text-gray-600"
          @click="toggle(g.key)"
        >
          <span
            class="text-[10px] text-gray-400 transition-transform"
            :class="collapsed.has(g.key) ? '-rotate-90' : ''"
          >▼</span>
          {{ g.label }}
          <span class="text-[11px] font-normal text-gray-400">{{ g.actions.length }}</span>
        </div>
        <div v-show="!collapsed.has(g.key)">
          <div
            v-for="a in g.actions.filter((x) => match(x.name, x.code))"
            :key="a.code"
            draggable="true"
            :data-code="a.code"
            :title="a.description ?? ''"
            class="ap-item mb-1.5 cursor-grab select-none rounded-lg border bg-white px-2.5 py-1.5 shadow-sm transition-all active:cursor-grabbing"
            :class="a.verify
              ? 'border-l-[3px] border-l-orange-400 !bg-orange-50/60'
              : 'border-gray-100 hover:-translate-y-px hover:border-blue-200 hover:shadow-md'"
          >
            <div class="flex items-center gap-1.5">
              <span class="text-[11px] text-gray-300">⠿</span>
              <span
                class="flex-1 truncate text-[13px] font-semibold"
                :class="a.verify ? 'text-orange-500' : ''"
              >{{ a.name }}</span>
              <span
                v-if="a.verify"
                class="rounded-full border border-orange-200 bg-orange-50 px-1.5 py-px text-[10px] text-orange-500"
              >验证类</span>
            </div>
            <div class="pl-[17px] font-mono text-[10.5px] text-gray-400">{{ a.code }}</div>
          </div>
        </div>
      </div>
      <div
        v-if="!enabledGroups.length"
        class="py-6 text-center text-[12.5px] text-gray-400"
      >
        {{ state.loading ? '加载中…' : '暂无原子方法，请到「原子方法」页导入 AW YAML' }}
      </div>
    </div>
  </div>
</template>
