<!--
  apps/web-ele/src/views/scenario/components/InsertAwModal.vue
  插入 AW 原子操作弹窗（重做）：左侧原子面板（分组+搜索）拖放/单击选定方法，
  右侧落点槽 + 由该 AW params_schema 驱动的参数表单；确认后由父组件 pushHist 追加到时间线末尾。
-->
<script setup lang="ts">
import type { ScenarioUserConfig } from '#/api/core/scenario';

import { computed, ref } from 'vue';

import {
  ElButton,
  ElDialog,
  ElInput,
  ElInputNumber,
  ElMessage,
  ElOption,
  ElSelect,
  ElSwitch,
} from 'element-plus';

import type { AtomParam } from '#/api/core/actionAtom';

import AtomPalette from './AtomPalette.vue';
import { useAtomActions } from '../composables/useAtomActions';

export interface AwInsertPayload {
  user: string;
  action_type: string;
  action_params: Record<string, any>;
  note?: string;
}

const props = defineProps<{ users: ScenarioUserConfig[] }>();
const emit = defineEmits<{ close: []; insert: [payload: AwInsertPayload] }>();

const { byCode, nameOf } = useAtomActions();

const user = ref(props.users[0]?.user ?? '');
const picked = ref<null | { code: string; name: string; verify: boolean }>(null);
const dynParams = ref<Record<string, any>>({});
const note = ref('');
const slotHot = ref(false);

const paramFields = computed<AtomParam[]>(() =>
  picked.value ? (byCode(picked.value.code)?.params_schema ?? []) : [],
);

/** 拖放落点槽：取 AtomPalette dragstart 写入的 text/plain = code */
function onSlotDrop(e: DragEvent) {
  e.preventDefault();
  slotHot.value = false;
  pickByCode(e.dataTransfer?.getData('text/plain') || '');
}

function onSlotDragOver(e: DragEvent) {
  e.preventDefault();
  slotHot.value = true;
}

/** 单击方法（事件冒泡自面板 .ap-item）与拖放等价 */
function onPaletteClick(e: MouseEvent) {
  const el = (e.target as HTMLElement)?.closest('.ap-item');
  const code = el?.getAttribute('data-code');
  if (code) pickByCode(code);
}

function pickByCode(code: string) {
  const hit = byCode(code);
  if (!hit) return; // 内置节点（screenshot/note）不在库中，忽略
  picked.value = { code: hit.code, name: hit.name, verify: hit.verify };
  dynParams.value = {};
}

function clearPick() {
  picked.value = null;
  dynParams.value = {};
}

function setParam(key: string, value: any) {
  dynParams.value = { ...dynParams.value, [key]: value };
}

function buildActionParams(): null | Record<string, any> {
  const out: Record<string, any> = {};
  for (const f of paramFields.value) {
    const v = dynParams.value[f.key];
    if (f.required && (v === undefined || v === null || v === '')) {
      ElMessage.warning(`请填写 ${f.label}`);
      return null;
    }
    if (v !== undefined && v !== null && v !== '') {
      out[f.key] = f.type === 'int' || f.type === 'number' ? Number(v) : v;
    }
  }
  return out;
}

function confirm() {
  if (!user.value) {
    ElMessage.warning('请选择归属用户');
    return;
  }
  if (!picked.value) {
    ElMessage.warning('请先拖入或单击选定一个方法');
    return;
  }
  const params = buildActionParams();
  if (params === null) return;
  const code = picked.value.code;
  // 验证类方法插入即转 verify 容器结构（source=verify，sub/target/timeout）
  const payload = picked.value.verify
    ? {
        action_type: 'verify',
        action_params: { sub: code, target: params.target ?? '', timeout: 5 },
      }
    : { action_type: code, action_params: params };
  emit('insert', { user: user.value, ...payload, note: note.value || undefined });
}
</script>

<template>
  <ElDialog
    :model-value="true"
    :title="picked ? `插入 · ${nameOf(picked.code)}（${picked.code}）` : '插入 AW 步骤'"
    width="880px"
    @close="emit('close')"
  >
    <div class="flex min-h-[420px] gap-4">
      <!-- 左：分组+搜索方法列表（可拖/可点） -->
      <div
        class="flex w-[300px] shrink-0 flex-col overflow-hidden rounded-lg border border-gray-100"
        @click="onPaletteClick"
      >
        <AtomPalette />
      </div>
      <!-- 右：落点槽 + params 驱动表单 -->
      <div class="flex min-w-0 flex-1 flex-col gap-3">
        <div
          class="flex min-h-[60px] items-center justify-center rounded-lg border border-dashed px-4 text-[13.5px] transition-all"
          :class="[
            picked ? 'border-solid border-blue-200 bg-blue-50/60' : 'border-gray-200 bg-gray-50/50 text-gray-400',
            slotHot ? '!border-blue-400 !bg-blue-50 text-blue-500' : '',
          ]"
          @dragover="onSlotDragOver"
          @dragleave="slotHot = false"
          @drop="onSlotDrop"
        >
          <span v-if="!picked">⬅ 从左侧把方法<b>拖到这里</b>（或单击方法直接选定）</span>
          <span v-else class="flex items-center gap-2 font-semibold">
            <ElTag :type="picked.verify ? 'warning' : 'primary'">{{ picked.name }}</ElTag>
            <span class="font-mono text-[11px] text-gray-400">{{ picked.code }}</span>
            <ElButton size="small" class="ml-2" @click="clearPick">重选</ElButton>
          </span>
        </div>

        <div class="min-h-0 flex-1 overflow-y-auto rounded-lg border border-gray-100 p-4">
          <div v-if="!picked" class="py-6 text-center text-[12.5px] text-gray-400">
            选定方法后按其导入的 params 渲染参数表单（每个 AW 字段不一样）
          </div>
          <template v-else>
            <div
              v-if="!paramFields.length"
              class="py-6 text-center text-[12.5px] text-gray-400"
            >该 AW 未配置 params —— 无参数，直接插入</div>
            <div v-for="f in paramFields" :key="f.key" class="mb-4">
              <template v-if="f.type === 'bool'">
                <div class="flex items-center gap-2">
                  <ElSwitch :model-value="Boolean(dynParams[f.key])"
                            @update:model-value="(v: any) => setParam(f.key, Boolean(v))" />
                  <span class="text-sm text-gray-600">{{ f.label }}</span>
                </div>
              </template>
              <template v-else>
                <div class="mb-1 text-sm text-gray-500">
                  {{ f.label }}<span v-if="f.required" class="text-red-500">*</span>
                </div>
                <ElSelect
                  v-if="f.type === 'enum'"
                  :model-value="dynParams[f.key] ?? ''"
                  class="w-full"
                  @update:model-value="(v: any) => setParam(f.key, v)"
                >
                  <ElOption v-for="o in f.options ?? []" :key="o" :label="o" :value="o" />
                </ElSelect>
                <ElInputNumber
                  v-else-if="f.type === 'int' || f.type === 'number'"
                  :model-value="dynParams[f.key]"
                  :step="f.type === 'number' ? 0.1 : 1"
                  class="!w-48"
                  @update:model-value="(v: any) => setParam(f.key, v)"
                />
                <ElInput
                  v-else
                  :model-value="dynParams[f.key]"
                  :placeholder="f.label"
                  @update:model-value="(v: any) => setParam(f.key, v)"
                />
              </template>
            </div>
            <div class="mb-2">
              <div class="mb-1 text-sm text-gray-500">备注（选填）</div>
              <ElInput v-model="note" type="textarea" :rows="2"
                       placeholder="一句话意图补充" />
            </div>
          </template>
        </div>

        <div class="flex items-center gap-2">
          <span class="text-sm text-gray-500">归属用户：</span>
          <span
            v-for="u in props.users"
            :key="u.user"
            class="cursor-pointer rounded-full border px-2.5 py-1 text-[12.5px]"
            :class="user === u.user
              ? 'border-blue-400 bg-blue-50 font-semibold text-blue-500'
              : 'border-gray-200 text-gray-500'"
            @click="user = u.user"
          >user{{ u.user }}{{ u.tag ? ` · ${u.tag}` : '' }}</span>
          <span class="ml-auto text-xs text-gray-400">插入到时间线末尾，可 ↑↓ 调序</span>
        </div>
      </div>
    </div>
    <template #footer>
      <ElButton @click="emit('close')">取消</ElButton>
      <ElButton type="primary" @click="confirm">插入步骤</ElButton>
    </template>
  </ElDialog>
</template>
