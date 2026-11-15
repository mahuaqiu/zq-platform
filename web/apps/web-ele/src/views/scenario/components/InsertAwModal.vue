<!-- apps/web-ele/src/views/scenario/components/InsertAwModal.vue -->
<!-- 插入 AW 原子操作弹窗：按类型渲染字段，确认后由父组件 pushHist 并追加到时间线末尾。 -->
<script setup lang="ts">
import type { ScenarioUserConfig } from '#/api/core/scenario';

import { computed, ref, watch } from 'vue';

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

import { TYPE_NAMES } from './scenarioTypes';

export interface AwInsertPayload {
  user: string;
  action_type: string;
  action_params: Record<string, any>;
}

const props = defineProps<{ users: ScenarioUserConfig[] }>();
const emit = defineEmits<{ close: []; insert: [payload: AwInsertPayload] }>();

/** 可插入的 AW 类型 */
const AW_TYPES = [
  'cmd_exec',
  'start_app',
  'stop_app',
  'navigate',
  'press',
  'wait',
];

const FIELD_LABELS: Record<string, string> = {
  cmd_exec: '命令',
  start_app: '包名 / 应用路径',
  stop_app: '包名 / 应用名',
  navigate: 'URL',
  press: '按键',
  wait: '时长（秒）',
};
const FIELD_PLACEHOLDERS: Record<string, string> = {
  start_app: 'Android/iOS 填包名，Windows 填 exe 路径',
  navigate: 'https://',
  press: 'enter / esc / tab / ctrl+c',
};

const actionType = ref('cmd_exec');
const user = ref(props.users[0]?.user ?? '');
const strValue = ref('');
const numValue = ref(3);
const background = ref(true);

// 切换类型时重置字段，避免上一类型的残留值被带入
watch(actionType, () => {
  strValue.value = '';
  numValue.value = 3;
});

const fieldLabel = computed(() => FIELD_LABELS[actionType.value] || '内容');
const title = computed(
  () => `插入 · ${TYPE_NAMES[actionType.value] || actionType.value}`,
);

function confirm() {
  if (!user.value) {
    ElMessage.warning('请选择归属用户');
    return;
  }
  if (actionType.value === 'wait') {
    if (!numValue.value || numValue.value < 1) {
      ElMessage.warning('请填写等待秒数');
      return;
    }
  } else if (!strValue.value.trim()) {
    ElMessage.warning('请填写内容');
    return;
  }
  const action_params: Record<string, any> =
    actionType.value === 'wait'
      ? { value: numValue.value }
      : { value: strValue.value };
  if (actionType.value === 'cmd_exec')
    action_params.background = background.value;
  emit('insert', {
    user: user.value,
    action_type: actionType.value,
    action_params,
  });
}
</script>

<template>
  <ElDialog
    :model-value="true"
    :title="title"
    width="520px"
    @close="emit('close')"
  >
    <div class="mb-4">
      <div class="mb-1 text-sm text-gray-500">类型</div>
      <ElSelect v-model="actionType" class="w-full">
        <ElOption
          v-for="t in AW_TYPES"
          :key="t"
          :label="`${TYPE_NAMES[t] || t}（${t}）`"
          :value="t"
        />
      </ElSelect>
    </div>
    <div class="mb-4">
      <div class="mb-1 text-sm text-gray-500">归属用户</div>
      <ElSelect
        v-model="user"
        class="w-full"
        placeholder="选择执行该步骤的用户"
      >
        <ElOption
          v-for="u in users"
          :key="u.user"
          :label="`user${u.user} · ${u.tag}`"
          :value="u.user"
        />
      </ElSelect>
    </div>
    <div class="mb-2">
      <div class="mb-1 text-sm text-gray-500">{{ fieldLabel }}</div>
      <ElInput
        v-if="actionType === 'cmd_exec'"
        v-model="strValue"
        type="textarea"
        :rows="3"
        class="font-mono"
        placeholder="例如：@tools/init_audio.ps1 或 net stop xxx"
      />
      <ElInputNumber
        v-else-if="actionType === 'wait'"
        v-model="numValue"
        :min="1"
        :max="3600"
        class="!w-40"
      />
      <ElInput
        v-else
        v-model="strValue"
        :placeholder="FIELD_PLACEHOLDERS[actionType] || ''"
      />
      <div
        v-if="actionType === 'cmd_exec'"
        class="mt-2 flex items-center gap-2"
      >
        <ElSwitch v-model="background" />
        <span class="text-sm text-gray-600">后台执行</span>
      </div>
    </div>
    <template #footer>
      <ElButton @click="emit('close')">取消</ElButton>
      <ElButton type="primary" @click="confirm">插入步骤</ElButton>
    </template>
  </ElDialog>
</template>
