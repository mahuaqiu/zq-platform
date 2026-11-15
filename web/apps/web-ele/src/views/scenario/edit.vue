<!-- apps/web-ele/src/views/scenario/edit.vue -->
<script setup lang="ts">
import type { Scenario, ScenarioStep } from '#/api/core/scenario';

import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';

import {
  ElButton, ElCard, ElCheckbox, ElInput, ElMessage, ElTag,
} from 'element-plus';

import {
  getScenarioDetailApi, saveScenarioApi, type StepIn,
} from '#/api/core/scenario';
import StepDrawer from './components/StepDrawer.vue';

defineOptions({ name: 'ScenarioEdit' });

const route = useRoute();
const router = useRouter();
const scenarioId = route.params.id as string;

const scenario = ref<Scenario | null>(null);
const steps = ref<ScenarioStep[]>([]);
const selected = ref<Set<string>>(new Set());
const drawerSid = ref<string | null>(null);
const filter = ref('all');
const keyword = ref('');
const history = ref<string[]>([]);

const USER_COLORS: Record<string, string> = {
  A: '#409EFF', B: '#67C23A', C: '#8B5CF6', D: '#E6A23C',
};
const TYPE_NAMES: Record<string, string> = {
  ocr_click: '点击OCR文字', ocr_input: 'OCR输入', input: '直接输入',
  paste: '粘贴', image_click: '点击图片', click: '点击坐标',
  swipe: '滑动', scroll: '滚动', press: '按键', ocr_wait: '验证点',
  ocr_assert: '验证点', cmd_exec: '命令行', navigate: '打开网页',
  wait: '等待', screenshot: '手动截图', verify: '验证点',
  start_app: '拉起APP', stop_app: '停止APP', manual: '手动截图',
};

const users = computed(() => [...new Set(steps.value.map((s) => s.user))].sort());
const laneOff = computed(() => {
  const n = users.value.length;
  return (i: number) => Math.round((i - (n - 1) / 2) * 52);
});
const offByUser = computed(() => {
  const map: Record<string, number> = {};
  users.value.forEach((u, i) => { map[u] = laneOff.value(i); });
  return map;
});

const visibleSteps = computed(() =>
  steps.value.filter((s) => {
    if (filter.value === 'dis') return s.enabled === false;
    if (filter.value !== 'all' && s.user !== filter.value) return false;
    if (keyword.value) {
      const t = `${s.action_params?.target || ''}${s.action_params?.value || ''}${s.note || ''}`.toLowerCase();
      if (!t.includes(keyword.value.toLowerCase())) return false;
    }
    return true;
  }),
);

function sideOf(user: string) {
  return (offByUser.value[user] ?? 0) < 0 ? 'side-l' : 'side-r';
}

function contentText(s: ScenarioStep) {
  const p = s.action_params || {};
  if (s.action_type === 'verify') return `验证「${p.target}」`;
  if (s.action_type === 'ocr_click') return `OCR 点击「${p.target}」`;
  if (s.action_type === 'ocr_input' || s.action_type === 'input') return `「${p.target}」= ${p.value}`;
  if (s.action_type === 'cmd_exec') return `$ ${p.value}`;
  if (s.action_type === 'wait') return `等待 ${p.time || p.value || 2} 秒`;
  if (s.action_type === 'screenshot') return '快照节点';
  return p.target || p.value || s.action_type;
}

function pushHist() {
  history.value.push(JSON.stringify(steps.value));
  if (history.value.length > 30) history.value.shift();
}

function undo() {
  const snap = history.value.pop();
  if (!snap) { ElMessage.warning('没有可撤销的操作'); return; }
  steps.value = JSON.parse(snap);
  if (drawerSid.value && !steps.value.find((s) => s.id === drawerSid.value)) drawerSid.value = null;
}

const filters = computed(() => {
  const cnt = (u: string) => steps.value.filter((s) => u === 'dis' ? !s.enabled : s.user === u && s.enabled).length;
  return [
    { k: 'all', label: `全部 ${steps.value.length}` },
    ...users.value.map((u) => ({ k: u, label: `user${u} ${cnt(u)}` })),
    { k: 'dis', label: `已禁用 ${cnt('dis')}` },
  ];
});

function toggleSelect(sid: string) {
  selected.value.has(sid) ? selected.value.delete(sid) : selected.value.add(sid);
  selected.value = new Set(selected.value);
}

async function batchDelete() {
  pushHist();
  steps.value = steps.value.filter((s) => !selected.value.has(s.id));
  selected.value.clear();
  ElMessage.success('已批量删除（Ctrl+Z 撤销）');
}

async function batchToggle(enable: boolean) {
  pushHist();
  steps.value.forEach((s) => { if (selected.value.has(s.id)) s.enabled = enable; });
  ElMessage.success(enable ? '已批量启用' : '已批量禁用');
}

function moveStep(s: ScenarioStep, dir: -1 | 1) {
  pushHist();
  const idx = steps.value.indexOf(s);
  const to = idx + dir;
  if (to < 0 || to >= steps.value.length) return;
  const [moved] = steps.value.splice(idx, 1);
  if (moved) steps.value.splice(to, 0, moved);
}

// 打开抽屉时先入撤销栈，使 Ctrl+Z 能回到打开前状态（抽屉内多次编辑共享一个撤销步）
function openDrawer(sid: string) {
  if (drawerSid.value === sid) return;
  pushHist();
  drawerSid.value = sid;
}

function openShot(url?: null | string) {
  if (url) window.open(url, '_blank');
}

async function removeStep(s: ScenarioStep) {
  pushHist();
  steps.value = steps.value.filter((x) => x.id !== s.id);
  if (drawerSid.value === s.id) drawerSid.value = null;
}

const saving = ref(false);

async function save() {
  if (saving.value) return;
  saving.value = true;
  try {
    // 编辑器保存：回传步骤 id + 元数据，screenshot_b64 不传 —— 后端按 id 就地更新保留已有截图
    const payload: StepIn[] = steps.value.map((s) => ({
      id: s.id, seq: s.seq, user: s.user, source: s.source,
      action_type: s.action_type, action_params: s.action_params || {},
      screenshot_b64: null, extra_shots_b64: undefined,
      enabled: s.enabled, note: s.note ?? undefined,
    }));
    await saveScenarioApi(scenarioId, {
      name: scenario.value?.name, steps: payload,
    });
    ElMessage.success('场景已保存');
  } catch {
    ElMessage.error('保存失败');
  } finally {
    saving.value = false;
  }
}

function onKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey) {
    const tag = (document.activeElement as HTMLElement)?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return;
    e.preventDefault(); undo();
  }
  if (e.key === 'Escape') drawerSid.value = null;
}

onMounted(async () => {
  scenario.value = await getScenarioDetailApi(scenarioId);
  steps.value = scenario.value?.steps || [];
  document.addEventListener('keydown', onKeydown);
});
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown));
</script>

<template>
  <Page auto-content-height>
    <ElCard class="mb-3">
      <div class="flex items-center gap-3">
        <ElButton text @click="router.push('/scenario/list')">←</ElButton>
        <span class="text-base font-semibold">{{ scenario?.name }}</span>
        <ElTag v-for="u in scenario?.users_config" :key="u.user" size="small" class="ml-1">
          {{ u.user }} · {{ u.tag }}
        </ElTag>
        <div class="flex-1"></div>
        <ElButton @click="ElMessage.info('插入 AW 将在二期提供')">插入AW</ElButton>
        <ElButton @click="undo">撤销</ElButton>
        <ElButton type="primary" :loading="saving" @click="save">保存</ElButton>
      </div>
    </ElCard>

    <ElCard class="mb-3">
      <div class="flex items-center gap-2 px-2 py-1">
        <ElTag v-for="f in filters" :key="f.k" :type="filter === f.k ? 'primary' : 'info'"
               class="cursor-pointer" @click="filter = f.k">{{ f.label }}</ElTag>
        <ElInput v-model="keyword" placeholder="搜索步骤" class="ml-2 w-50" clearable />
        <span class="ml-auto text-xs text-gray-400">勾选步骤可批量操作 · 点击缩略图看大图</span>
      </div>
    </ElCard>

    <ElCard>
      <div v-if="selected.size" class="sticky top-0 z-10 flex items-center gap-2 bg-blue-50 px-4 py-2 text-sm">
        已选 {{ selected.size }} 步
        <ElButton size="small" type="danger" @click="batchDelete">批量删除</ElButton>
        <ElButton size="small" @click="batchToggle(false)">批量禁用</ElButton>
        <ElButton size="small" @click="batchToggle(true)">批量启用</ElButton>
        <ElButton size="small" text @click="selected.clear()">取消选择</ElButton>
      </div>
      <div class="relative px-4 py-2">
        <!-- 泳道主干线：每用户一条中央加粗竖线，卡片向中间靠齐 -->
        <div class="pointer-events-none absolute bottom-0 top-12 flex w-full">
          <div v-for="u in users" :key="u" class="relative flex-1">
            <div class="absolute bottom-0 left-1/2 top-0 w-2 -translate-x-1/2 rounded"
                 :style="{ background: USER_COLORS[u], opacity: 0.4 }"></div>
          </div>
        </div>
        <div class="sticky top-0 z-10 mb-2 flex justify-center gap-3 bg-white pt-2">
          <span v-for="u in users" :key="u"
                class="flex items-center gap-1 rounded-full border bg-white px-3 py-1 text-xs shadow-sm"
                :style="{ borderColor: USER_COLORS[u] }">
            <span class="flex size-5 items-center justify-center rounded-full text-[10px] font-bold text-white"
                  :style="{ background: USER_COLORS[u] }">{{ u }}</span>
            user{{ u }}
          </span>
        </div>
        <div v-for="s in visibleSteps" :key="s.id"
             class="relative my-2 cursor-pointer"
             :class="[sideOf(s.user), s.enabled ? '' : 'opacity-50']"
             @click="openDrawer(s.id)">
          <span class="absolute top-1/2 z-10 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px] bg-white"
                :class="s.source === 'manual' ? 'rounded-sm' : ''"
                :style="{ left: `calc(50% + ${offByUser[s.user]}px)`, borderColor: USER_COLORS[s.user] }"></span>
          <div class="group flex items-center gap-3 rounded-lg border bg-white p-3 shadow-sm transition hover:shadow-md"
               :class="sideOf(s.user) === 'side-l' ? 'ml-auto mr-[calc(50%+70px)]' : 'ml-[calc(50%+70px)]'"
               style="width: fit-content; min-width: 280px; max-width: calc(50% - 70px)">
            <ElCheckbox :model-value="selected.has(s.id)" @click.stop="toggleSelect(s.id)" />
            <img v-if="s.screenshot_url" :src="s.screenshot_url"
                 class="h-10 w-[72px] cursor-zoom-in rounded border object-cover"
                 @click.stop="openShot(s.screenshot_url)" />
            <div class="min-w-0 flex-1">
              <div class="mb-1 flex flex-wrap items-center gap-2">
                <span class="font-mono text-xs text-gray-400">{{ String(s.seq).padStart(2, '0') }}</span>
                <ElTag size="small">{{ TYPE_NAMES[s.action_type] || s.action_type }}</ElTag>
                <ElTag v-if="s.source === 'manual'" size="small" type="info">手动插入</ElTag>
              </div>
              <div class="truncate text-sm text-gray-600">{{ contentText(s) }}</div>
            </div>
            <div class="hidden gap-1 group-hover:flex">
              <ElButton size="small" text @click.stop="moveStep(s, -1)">↑</ElButton>
              <ElButton size="small" text @click.stop="moveStep(s, 1)">↓</ElButton>
              <ElButton size="small" text type="danger" @click.stop="removeStep(s)">删除</ElButton>
            </div>
          </div>
        </div>
      </div>
    </ElCard>

    <StepDrawer v-if="drawerSid" :step="steps.find((s) => s.id === drawerSid)!"
                @close="drawerSid = null" />
  </Page>
</template>
