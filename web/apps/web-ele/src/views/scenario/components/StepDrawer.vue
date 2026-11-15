<!-- apps/web-ele/src/views/scenario/components/StepDrawer.vue -->
<script setup lang="ts">
import type { ScenarioStep } from '#/api/core/scenario';

import { computed, ref, watch } from 'vue';

import {
  ElButton,
  ElInput,
  ElInputNumber,
  ElMessage,
  ElOption,
  ElOptionGroup,
  ElSelect,
  ElTag,
} from 'element-plus';

import {
  buildTypeChange,
  effectiveType,
  groupOf,
  isVerifyType,
  SUB_NAMES,
  TYPE_GROUPS,
  TYPE_NAMES,
  typeLabel,
  VERIFY_SUBS,
} from './scenarioTypes';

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
// verify 步骤以 sub 作为下拉回显值（verify 本身不在选项中，选验证类型即转为 verify 结构）
const actionType = ref(effectiveType(props.step));

function syncFromStep() {
  actionType.value = effectiveType(props.step);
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
    return `验证点 · ${SUB_NAMES[sub] || sub}`;
  }
  return typeLabel(props.step.action_type);
});

// 当前有效类型所在分组（下拉中整组禁选，与卡片归类菜单同一份映射）
const disabledGroupKey = computed(
  () => groupOf(effectiveType(props.step))?.key ?? '',
);

// 抽屉打开期间若步骤被外部替换（撤销重建数组）或卡片侧改了类型（如归类菜单），本地表单随之重同步
watch(
  () => [props.step, props.step.action_type, props.step.action_params] as const,
  () => syncFromStep(),
);

function saveParams() {
  // 写回 prop 对象（与 note/action_type 直接改 prop 风格一致），否则编辑只留在本地副本
  props.step.action_params = { ...params.value };
  emit('changed');
}
function saveNote() {
  props.step.note = note.value;
  emit('changed');
  ElMessage.success('步骤已更新');
}

function onTypeChange(picked: string) {
  if (picked === effectiveType(props.step)) return;
  emit('history'); // 归类转换属结构性变更，先入撤销栈
  const next = buildTypeChange(props.step, picked);
  props.step.action_type = next.action_type;
  props.step.source = next.source;
  props.step.action_params = next.action_params;
  params.value = { ...next.action_params };
  emit('changed');
  ElMessage.success(
    `已归类为：${typeLabel(picked)}${isVerifyType(picked) ? '（验证点）' : ''}`,
  );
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
        <div class="mb-1 text-sm text-gray-500">操作类型（重新归类）</div>
        <ElSelect v-model="actionType" class="w-full" @change="onTypeChange">
          <ElOptionGroup v-for="g in TYPE_GROUPS" :key="g.key" :label="g.label">
            <ElOption
              v-for="t in g.types"
              :key="t"
              :label="`${TYPE_NAMES[t] || t}${isVerifyType(t) ? ' ⚑' : ''}`"
              :value="t"
              :disabled="g.key === disabledGroupKey"
            />
          </ElOptionGroup>
          <ElOptionGroup label="证据 / 快照">
            <ElOption label="手动截图" value="screenshot" />
            <ElOption label="备注" value="note" />
          </ElOptionGroup>
        </ElSelect>
        <div class="mt-1 text-xs text-gray-400">
          跨分组重新归类；选验证类型（⚑）将转为验证点步骤
        </div>
      </div>
      <!-- verify 步骤：sub / target / timeout 可编辑表单，经 saveParams 写回 action_params -->
      <template v-if="step.action_type === 'verify'">
        <div class="mb-4">
          <div class="mb-1 text-sm text-gray-500">验证方式</div>
          <ElSelect v-model="params.sub" class="w-full" @change="saveParams">
            <ElOption
              v-for="t in VERIFY_SUBS"
              :key="t"
              :label="SUB_NAMES[t] || t"
              :value="t"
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
