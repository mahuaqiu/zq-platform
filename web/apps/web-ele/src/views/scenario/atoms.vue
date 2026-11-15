<!-- apps/web-ele/src/views/scenario/atoms.vue -->
<!-- 原子方法管理页：分组列表 + YAML 导入(唯一批量写入口，不做新建) + 启停/排序/删除。 -->
<script setup lang="ts">
import type { AtomGroup } from '#/api/core/actionAtom';

import { computed, onMounted, ref } from 'vue';

import { Page } from '@vben/common-ui';

import {
  ElButton, ElCard, ElDialog, ElInput, ElMessage, ElMessageBox,
  ElSwitch, ElTag,
} from 'element-plus';

import { useAtomActions } from './composables/useAtomActions';

defineOptions({ name: 'ScenarioAtoms' });

const { state, load, importYaml, updateAtom, moveAtom, deleteAtom } =
  useAtomActions();

const keyword = ref('');
const collapsed = ref<Set<string>>(new Set());

const stat = computed(() => {
  const actions = state.allGroups.flatMap((g) => g.actions);
  return {
    groups: state.allGroups.length,
    total: actions.length,
    verify: actions.filter((a) => a.verify).length,
  };
});

function toggleGroup(key: string) {
  const next = new Set(collapsed.value);
  if (next.has(key)) {
    next.delete(key);
  } else {
    next.add(key);
  }
  collapsed.value = next;
}

function match(name: string, code: string, desc?: null | string) {
  const k = keyword.value.trim().toLowerCase();
  return (
    !k ||
    name.toLowerCase().includes(k) ||
    code.toLowerCase().includes(k) ||
    (desc ?? '').toLowerCase().includes(k)
  );
}

const filteredGroups = computed<AtomGroup[]>(() =>
  state.allGroups.map((g) => ({
    ...g,
    actions: g.actions.filter((a) => match(a.name, a.code, a.description)),
  })),
);

// ---- YAML 导入弹窗 ----
const importOpen = ref(false);
const importing = ref(false);
const importTab = ref<'file' | 'paste'>('file');
const yamlText = ref('');
const fileName = ref('');
const preview = ref<null | { added: number; groups: number; updated: number }>(null);

async function openImport() {
  importOpen.value = true;
  importTab.value = 'file';
  yamlText.value = '';
  fileName.value = '';
  preview.value = null;
}

async function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  fileName.value = file.name;
  yamlText.value = await file.text();
  preview.value = null;
}

/** 前端预解析做轻校验（结构与分组引用），真正校验以后端 400 为准 */
function localValidate(): null | string {
  if (!yamlText.value.trim()) return '请先选择文件或粘贴 YAML';
  return null;
}

async function doImport() {
  const err = localValidate();
  if (err) {
    ElMessage.warning(err);
    return;
  }
  importing.value = true;
  try {
    const res = await importYaml(yamlText.value);
    preview.value = res;
    ElMessage.success(`导入完成：新增 ${res.added} · 更新 ${res.updated}`);
    await load(true);
    setTimeout(() => {
      importOpen.value = false;
    }, 600);
  } catch (error: any) {
    // requestClient 对非 2xx 抛错，detail 在 error.response?.data?.detail
    const detail =
      error?.response?.data?.detail || error?.message || '导入失败，请检查 YAML';
    ElMessageBox.alert(String(detail), '导入失败', { type: 'error' }).catch(
      () => {},
    );
  } finally {
    importing.value = false;
  }
}

// ---- 行内管理 ----
async function onToggleEnabled(code: string, enabled: boolean) {
  try {
    await updateAtom(code, { enabled });
  } finally {
    await load(true);
  }
}

async function onMove(code: string, dir: -1 | 1) {
  const ok = await moveAtom(code, dir);
  if (ok) await load(true);
}

async function onRemove(code: string, name: string) {
  ElMessageBox.confirm(`删除「${name}」后仅从清单移除，已有步骤不受影响。`, '删除原子方法', {
    type: 'warning',
  })
    .then(async () => {
      await deleteAtom(code);
      await load(true);
      ElMessage.success('已删除');
    })
    .catch(() => {});
}

onMounted(() => {
  load(true);
});
</script>

<template>
  <Page auto-content-height>
    <ElCard class="flex h-full min-h-0 flex-col body-full">
      <div class="mb-3 flex items-center gap-3">
        <ElInput
          v-model="keyword"
          placeholder="搜索 code / 中文名 / 描述"
          class="w-56"
          clearable
        />
        <ElButton type="primary" @click="openImport">⬆ 导入 AW YAML</ElButton>
        <span class="text-xs text-gray-400">方法清单以 YAML 导入为唯一写入口</span>
        <div class="ml-auto text-[13px] text-gray-400">
          共 <b class="text-gray-800">{{ stat.groups }}</b> 组 ·
          <b class="text-gray-800">{{ stat.total }}</b> 个方法 · 验证类
          <b class="text-gray-800">{{ stat.verify }}</b>
        </div>
      </div>

      <div class="min-h-0 flex-1 overflow-y-auto">
        <div v-for="g in filteredGroups" :key="g.key" class="mb-2.5">
          <div
            class="flex cursor-pointer select-none items-center gap-2 rounded-t-lg border border-gray-100 bg-gray-50 px-3.5 py-2"
            @click="toggleGroup(g.key)"
          >
            <span
              class="text-[10px] text-gray-400 transition-transform"
              :class="collapsed.has(g.key) ? '-rotate-90' : ''"
            >▼</span>
            <b class="text-[13.5px]">{{ g.label }}</b>
            <span class="text-xs text-gray-400">{{ g.actions.length }} 个方法</span>
          </div>
          <div
            v-show="!collapsed.has(g.key)"
            class="overflow-hidden rounded-b-lg border border-t-0 border-gray-100"
          >
            <div
              v-for="a in g.actions"
              :key="a.code"
              class="group flex items-center gap-3 border-b border-gray-50 bg-white px-3.5 py-2 last:border-b-0 hover:bg-blue-50/30"
            >
              <span class="w-52 font-mono text-[12.5px] text-gray-600">{{ a.code }}</span>
              <span class="w-36 text-[13.5px] font-medium">{{ a.name }}</span>
              <ElTag v-if="a.verify" type="warning" size="small">验证类</ElTag>
              <span class="flex-1 truncate text-[12.5px] text-gray-400">
                {{ a.description || '—' }}
              </span>
              <span
                class="rounded border border-dashed border-gray-200 px-1.5 py-0.5 text-[11px] text-gray-400"
              >{{ a.source === 'manual' ? '手动' : '导入' }}</span>
              <ElSwitch
                :model-value="a.enabled"
                @change="(v: any) => onToggleEnabled(a.code, Boolean(v))"
              />
              <div
                class="flex items-center gap-1.5 opacity-30 transition-opacity group-hover:opacity-100"
              >
                <button
                  class="h-6 w-6 rounded border border-gray-200 bg-white text-xs text-gray-500 hover:border-blue-200 hover:text-blue-500"
                  @click="onMove(a.code, -1)"
                >↑</button>
                <button
                  class="h-6 w-6 rounded border border-gray-200 bg-white text-xs text-gray-500 hover:border-blue-200 hover:text-blue-500"
                  @click="onMove(a.code, 1)"
                >↓</button>
                <button
                  class="h-6 w-6 rounded border border-red-100 bg-white text-xs text-red-400 hover:bg-red-50"
                  @click="onRemove(a.code, a.name)"
                >🗑</button>
              </div>
            </div>
          </div>
        </div>
        <div v-if="!filteredGroups.length" class="py-10 text-center text-sm text-gray-400">
          {{ state.loading ? '加载中…' : '暂无原子方法，请导入 AW YAML' }}
        </div>
      </div>
    </ElCard>

    <!-- 导入 AW YAML 弹窗 -->
    <ElDialog v-model="importOpen" title="导入 AW YAML" width="720px">
      <div class="mb-3 flex items-center gap-2">
        <button
          class="rounded px-3 py-1.5 text-[13px]"
          :class="importTab === 'file' ? 'bg-blue-50 font-semibold text-blue-500' : 'text-gray-500'"
          @click="importTab = 'file'"
        >上传文件</button>
        <button
          class="rounded px-3 py-1.5 text-[13px]"
          :class="importTab === 'paste' ? 'bg-blue-50 font-semibold text-blue-500' : 'text-gray-500'"
          @click="importTab = 'paste'"
        >粘贴文本</button>
      </div>
      <div v-show="importTab === 'file'">
        <label
          class="block cursor-pointer rounded-lg border border-dashed border-gray-200 bg-gray-50/50 px-4 py-6 text-center text-[13px] text-gray-400 hover:border-blue-300 hover:text-blue-500"
        >
          <input type="file" accept=".yaml,.yml" class="hidden" @change="onFileChange" />
          <template v-if="fileName">
            已选择 <b class="text-blue-500">{{ fileName }}</b>（点击可重选）
          </template>
          <template v-else>
            选择 <b>.yaml / .yml</b> 文件（由 testcase 工程脚本生成）
          </template>
        </label>
      </div>
      <div v-show="importTab === 'paste'">
        <ElInput
          v-model="yamlText"
          type="textarea"
          :rows="10"
          class="font-mono"
          placeholder="粘贴 AW YAML 内容…"
        />
      </div>
      <div
        v-if="importTab === 'file' && yamlText"
        class="mt-2 text-xs text-gray-400"
      >已读取 {{ fileName }}（{{ yamlText.length }} 字符），点击「确认导入」提交后端解析</div>
      <template #footer>
        <ElButton @click="importOpen = false">取消</ElButton>
        <ElButton
          type="primary"
          :disabled="!yamlText.trim()"
          :loading="importing"
          @click="doImport"
        >确认导入</ElButton>
      </template>
    </ElDialog>
  </Page>
</template>

<style scoped>
.body-full :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
</style>
