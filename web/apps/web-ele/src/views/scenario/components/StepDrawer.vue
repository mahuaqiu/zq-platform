<!-- apps/web-ele/src/views/scenario/components/StepDrawer.vue -->
<script setup lang="ts">
import type { ScenarioStep } from '#/api/core/scenario';

import { computed, ref, watch } from 'vue';

import {
  ElButton,
  ElInput,
  ElInputNumber,
  ElMessage,
  ElSelect,
  ElTag,
} from 'element-plus';

import {
  effectiveType,
  typeLabel,
} from './scenarioTypes';

import { useAtomActions } from '../composables/useAtomActions';

const props = defineProps<{ step: ScenarioStep }>();
// history：结构性变更（归类转换）前通知父组件 pushHist；insertVerify：在当前步骤后插入验证点；preview：点击截图打开灯箱
const emit = defineEmits<{
  changed: [];
  close: [];
  history: [];
  insertVerify: [];
  preview: [];
}>();

const note = ref(props.step.note ?? '');
const params = ref<Record<string, any>>({ ...props.step.action_params });

function syncFromStep() {
  params.value = { ...props.step.action_params };
  note.value = props.step.note ?? '';
  // verify 步骤缺省超时兜底为 5
  if (
    props.step.action_type === 'verify' &&
    params.value.timeout === undefined
  ) {
    params.value.timeout = 5;
  }
}

const title = computed(() => {
  if (props.step.action_type === 'verify') {
    const sub = String(props.step.action_params?.sub || 'ocr_assert');
    return `验证点 · ${typeLabel(sub)}`;
  }
  return typeLabel(props.step.action_type);
});

// 验证方式下拉：来自原子方法库的 verify:true 方法（YAML 导入联动）
const verifySubs = computed(() =>
  useAtomActions()
    .enabledGroups.value.flatMap((g) => g.actions.filter((a) => a.verify))
    .map((a) => ({ code: a.code, name: a.name })),
);

// 抽屉打开期间若步骤被外部替换（撤销重建数组）或卡片侧拖拽改了类型，本地表单随之重同步
watch(
  () => [props.step, props.step.action_type, props.step.action_params] as const,
  () => syncFromStep(),
);

function saveParams() {
  // 写回 prop 对象（与 note 直接改 prop 风格一致），否则编辑只留在本地副本
  props.step.action_params = { ...params.value };
  emit('changed');
}
function saveNote() {
  props.step.note = note.value;
  emit('changed');
  ElMessage.success('步骤已更新');
}
</script>

<template>
  <div
    class="fixed bottom-0 right-0 top-0 z-[600] flex w-[560px] flex-col bg-white shadow-2xl"
  >
    <div class="flex items-center gap-3 border-b px-5 py-3">
      <span class="font-mono text-sm text-gray-400"
        >STEP {{ String(step.seq).padStart(2, '0') }}</span
      >
      <span class="font-semibold">编辑步骤</span>
      <ElTag
        size="small"
        :type="step.action_type === 'verify' ? 'warning' : undefined"
      >
        {{ title }}
      </ElTag>
      <ElButton class="ml-auto" text @click="emit('close')">✕</ElButton>
    </div>
    <div class="flex-1 overflow-y-auto p-5">
      <img
        v-if="step.screenshot_url"
        :src="step.screenshot_url"
        class="mb-4 w-full cursor-zoom-in rounded-lg border shadow"
        title="点击查看大图"
        @click="emit('preview')"
      />
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">操作类型</div>
        <div class="flex items-center gap-2">
          <ElTag :type="step.action_type === 'verify' ? 'warning' : 'info'" size="large">
            {{ typeLabel(effectiveType(step)) }}
          </ElTag>
          <span class="text-xs text-gray-400">改类型请从右侧原子面板拖到卡片上</span>
        </div>
      </div>
      <!-- verify 步骤：sub / target / timeout 可编辑表单，经 saveParams 写回 action_params -->
      <template v-if="step.action_type === 'verify'">
        <div class="mb-4">
          <div class="mb-1 text-sm text-gray-500">验证方式</div>
          <ElSelect v-model="params.sub" class="w-full" @change="saveParams">
            <ElOption
              v-for="s in verifySubs"
              :key="s.code"
              :label="s.name"
              :value="s.code"
            />
          </ElSelect>
        </div>
        <div class="mb-4">
          <div class="mb-1 text-sm text-gray-500">目标（文字 / 图片名）</div>
          <ElInput v-model="params.target" @change="saveParams" />
        </div>
        <div class="mb-4">
          <div class="mb-1 text-sm text-gray-500">超时（秒）</div>
          <ElInputNumber
            v-model="params.timeout"
            :min="1"
            :max="120"
            @change="saveParams"
          />
        </div>
      </template>
      <!-- note 步骤：textarea 编辑 params.text，经 saveParams 写回 -->
      <template v-else-if="step.action_type === 'note'">
        <div class="mb-4">
          <div class="mb-1 text-sm text-gray-500">备注内容</div>
          <ElInput
            v-model="params.text"
            type="textarea"
            :rows="3"
            placeholder="备注内容…"
            @change="saveParams"
          />
        </div>
      </template>
      <template v-else>
        <div v-if="params.target !== undefined" class="mb-4">
          <div class="mb-1 text-sm text-gray-500">目标文字</div>
          <ElInput v-model="params.target" @change="saveParams" />
        </div>
        <div v-if="params.value !== undefined" class="mb-4">
          <div class="mb-1 text-sm text-gray-500">内容</div>
          <ElInput
            v-model="params.value"
            type="textarea"
            :rows="2"
            @change="saveParams"
          />
        </div>
      </template>
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">备注</div>
        <ElInput v-model="note" type="textarea" :rows="2" @change="saveNote" />
      </div>
    </div>
    <div class="flex gap-2 border-t p-4">
      <ElButton @click="emit('insertVerify')">插入验证点</ElButton>
      <ElButton type="primary" class="ml-auto" @click="emit('close')">
        完成
      </ElButton>
    </div>
  </div>
</template>
