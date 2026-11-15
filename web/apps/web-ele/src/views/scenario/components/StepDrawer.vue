<!-- apps/web-ele/src/views/scenario/components/StepDrawer.vue -->
<script setup lang="ts">
import type { ScenarioStep } from '#/api/core/scenario';

import { computed, ref } from 'vue';

import { ElButton, ElInput, ElMessage, ElOption, ElSelect, ElTag } from 'element-plus';

const props = defineProps<{ step: ScenarioStep }>();
const emit = defineEmits<{ changed: []; close: [] }>();

const note = ref(props.step.note ?? '');
const params = ref({ ...props.step.action_params });
const actionType = ref(props.step.action_type);
const TYPE_NAMES: Record<string, string> = {
  ocr_click: '点击OCR文字', ocr_input: 'OCR输入', input: '直接输入',
  image_click: '点击图片', click: '点击坐标', cmd_exec: '命令行',
  wait: '等待', verify: '验证点', screenshot: '手动截图',
  navigate: '打开网页', press: '按键',
};

const title = computed(() => TYPE_NAMES[props.step.action_type] || props.step.action_type);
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
</script>

<template>
  <div class="fixed bottom-0 right-0 top-0 z-[600] flex w-[560px] flex-col bg-white shadow-2xl">
    <div class="flex items-center gap-3 border-b px-5 py-3">
      <span class="font-mono text-sm text-gray-400">STEP {{ String(step.seq).padStart(2, '0') }}</span>
      <span class="font-semibold">编辑步骤</span>
      <ElTag size="small">{{ title }}</ElTag>
      <ElButton class="ml-auto" text @click="emit('close')">✕</ElButton>
    </div>
    <div class="flex-1 overflow-y-auto p-5">
      <img v-if="step.screenshot_url" :src="step.screenshot_url"
           class="mb-4 w-full rounded-lg border shadow" />
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">操作类型（重新归类）</div>
        <ElSelect v-model="actionType" class="w-full"
                  @change="() => { step.action_type = actionType; emit('changed'); }">
          <ElOption v-for="(name, key) in TYPE_NAMES" :key="key" :label="name" :value="key" />
        </ElSelect>
      </div>
      <div v-if="params.target !== undefined" class="mb-4">
        <div class="mb-1 text-sm text-gray-500">目标文字</div>
        <ElInput v-model="params.target" @change="saveParams" />
      </div>
      <div v-if="params.value !== undefined" class="mb-4">
        <div class="mb-1 text-sm text-gray-500">内容</div>
        <ElInput v-model="params.value" type="textarea" :rows="2" @change="saveParams" />
      </div>
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">备注</div>
        <ElInput v-model="note" type="textarea" :rows="2" @change="saveNote" />
      </div>
    </div>
    <div class="flex gap-2 border-t p-4">
      <ElButton type="primary" class="ml-auto" @click="emit('close')">完成</ElButton>
    </div>
  </div>
</template>
