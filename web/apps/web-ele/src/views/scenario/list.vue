<!-- apps/web-ele/src/views/scenario/list.vue -->
<script setup lang="ts">
import type { Scenario } from '#/api/core/scenario';

import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';
import { useAccessStore } from '@vben/stores';

import {
  ElButton, ElCard, ElDialog, ElInput, ElMessage, ElMessageBox, ElOption,
  ElPagination, ElSelect, ElTable, ElTableColumn, ElTag,
} from 'element-plus';

import {
  createScenarioApi, deleteScenarioApi, exportScenarioUrl, getScenarioListApi,
  getTagOptionsApi, startRecordApi, stopRecordApi,
} from '#/api/core/scenario';
import { useNamespaceStore } from '../env-machine/store';

defineOptions({ name: 'ScenarioList' });

const router = useRouter();
const loading = ref(false);
const total = ref(0);
const query = reactive({ page: 1, page_size: 20, keyword: '' });
const rows = ref<Scenario[]>([]);

async function loadData() {
  loading.value = true;
  try {
    const res = await getScenarioListApi({ ...query });
    rows.value = res.items;
    total.value = res.total;
  } finally {
    loading.value = false;
  }
}

// ---- 新建场景配置弹窗（替代一期 ElMessageBox.prompt 直进工作台） ----
const namespaceStore = useNamespaceStore();
const createOpen = ref(false);
const creating = ref(false);
const tagOptions = ref<string[]>([]);
const createForm = reactive({
  name: '', description: '', namespace: '',
  users: [] as { tag: string }[],
});
// 设备池下拉：复用 namespace store（namespaceOptions 首项为「全部」空值，过滤掉）
const poolOptions = computed(() => namespaceStore.namespaceOptions.filter((o) => o.value));

function userLetter(i: number) {
  return String.fromCharCode(65 + i);
}

async function loadTagOptions() {
  tagOptions.value = createForm.namespace ? await getTagOptionsApi(createForm.namespace) : [];
}

/** 标签默认值：优先保留一期 A/web、B/windows 语义（标签列表含则选它），否则取第一个 */
function defaultTag(preferred: string) {
  return tagOptions.value.includes(preferred) ? preferred : (tagOptions.value[0] || '');
}

async function openCreate() {
  await namespaceStore.loadNamespaceConfig();
  createForm.name = '';
  createForm.description = '';
  // 默认设备池：第一个可用池（替代一期写死的 Gamma）
  createForm.namespace = poolOptions.value[0]?.value || '';
  await loadTagOptions();
  createForm.users = [{ tag: defaultTag('web') }, { tag: defaultTag('windows') }];
  createOpen.value = true;
}

// 切换设备池：重新拉取标签并清空已选标签
async function onPoolChange() {
  await loadTagOptions();
  createForm.users.forEach((u) => { u.tag = ''; });
}

// 校验：名称非空 + 已选设备池 + ≥1 个用户 + 每行标签必选
const canCreate = computed(() => Boolean(createForm.name.trim()) && Boolean(createForm.namespace)
  && createForm.users.length >= 1 && createForm.users.every((u) => u.tag));

async function confirmCreate() {
  if (!canCreate.value || creating.value) return;
  creating.value = true;
  try {
    const created = await createScenarioApi({
      name: createForm.name.trim(),
      description: createForm.description.trim() || undefined,
      namespace: createForm.namespace,
      users_config: createForm.users.map((u, i) => ({ user: userLetter(i), tag: u.tag })),
    });
    await startRecordApi(created.id);
    createOpen.value = false;
    router.push(`/scenario/record/${created.id}`);
  } catch {
    ElMessage.error('创建场景失败，请重试');
  } finally {
    creating.value = false;
  }
}

async function resume(row: Scenario) {
  await startRecordApi(row.id);
  router.push(`/scenario/record/${row.id}`);
}

function abandon(row: Scenario) {
  ElMessageBox.confirm(`「${row.name}」尚未保存，放弃后将从列表移除。`, '放弃本次录制？', { type: 'warning' })
    .then(async () => {
      await stopRecordApi(row.id, true);
      await deleteScenarioApi(row.id);
      ElMessage.success('已放弃本次录制，设备已释放');
      loadData();
    })
    .catch(() => {});
}

function edit(row: Scenario) {
  router.push(`/scenario/edit/${row.id}`);
}

function doExport(row: Scenario) {
  // 浏览器原生下载无法带 Authorization Header，走 ?token= 鉴权
  // （后端白名单见 backend-fastapi/utils/auth_middleware.py QUERY_TOKEN_ALLOWED_PATTERNS）
  window.open(exportScenarioUrl(row.id) + '?token=' + (useAccessStore().accessToken ?? ''));
}

function remove(row: Scenario) {
  ElMessageBox.confirm(`确定删除「${row.name}」吗？`, '删除场景', { type: 'warning' })
    .then(async () => {
      await deleteScenarioApi(row.id);
      ElMessage.success('已删除');
      loadData();
    })
    .catch(() => {});
}

onMounted(loadData);
</script>

<template>
  <Page auto-content-height>
    <ElCard>
      <div class="mb-3 flex items-center gap-3">
        <ElInput v-model="query.keyword" placeholder="场景名称" class="w-50" clearable
                 @keyup.enter="query.page = 1; loadData()" />
        <ElButton type="primary" @click="query.page = 1; loadData()">搜索</ElButton>
        <div class="flex-1"></div>
        <ElButton type="primary" @click="openCreate">＋ 新建录制场景</ElButton>
      </div>
      <ElTable :data="rows" v-loading="loading" stripe>
        <ElTableColumn prop="name" label="场景名称" min-width="200">
          <template #default="{ row }">
            <span class="cursor-pointer font-semibold" @click="row.status === 'saved' && edit(row)">
              {{ row.name }}
            </span>
            <ElTag v-if="row.status === 'draft'" type="danger" size="small" class="ml-2">
              <span class="mr-1 inline-block size-1.5 animate-pulse rounded-full bg-red-500"></span>
              录制中 · 未保存
            </ElTag>
          </template>
        </ElTableColumn>
        <ElTableColumn label="场景用户" min-width="200">
          <template #default="{ row }">
            <ElTag v-for="u in row.users_config" :key="u.user" size="small" class="mr-1">
              {{ u.user }} · {{ u.tag }}
            </ElTag>
          </template>
        </ElTableColumn>
        <ElTableColumn prop="sys_create_datetime" label="创建时间" width="170" />
        <ElTableColumn label="操作" width="240" align="right">
          <template #default="{ row }">
            <template v-if="row.status === 'draft'">
              <ElButton size="small" type="primary" @click="resume(row)">继续录制</ElButton>
              <ElButton size="small" type="danger" plain @click="abandon(row)">放弃</ElButton>
            </template>
            <template v-else>
              <ElButton size="small" @click="edit(row)">编辑</ElButton>
              <ElButton size="small" @click="doExport(row)">导出步骤</ElButton>
              <ElButton size="small" type="danger" plain @click="remove(row)">删除</ElButton>
            </template>
          </template>
        </ElTableColumn>
      </ElTable>
      <div class="mt-3 flex justify-end">
        <ElPagination layout="prev, pager, next, total" :total="total"
          :current-page="query.page" :page-size="query.page_size"
          @current-change="(p: number) => { query.page = p; loadData(); }" />
      </div>
    </ElCard>

    <!-- 新建场景配置弹窗：取消零副作用（仅读取类请求），确认后直进工作台 -->
    <ElDialog v-model="createOpen" title="新建录制场景" width="520px">
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">名称（必填）</div>
        <ElInput v-model="createForm.name" placeholder="场景名称" maxlength="100" />
      </div>
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">描述（选填）</div>
        <ElInput v-model="createForm.description" type="textarea" :rows="2"
                 placeholder="场景用途说明…" />
      </div>
      <div class="mb-4">
        <div class="mb-1 text-sm text-gray-500">设备池</div>
        <ElSelect v-model="createForm.namespace" class="w-full" placeholder="选择设备池"
                  @change="onPoolChange">
          <ElOption v-for="o in poolOptions" :key="o.value" :label="o.label" :value="o.value" />
        </ElSelect>
      </div>
      <div class="mb-2">
        <div class="mb-1 text-sm text-gray-500">场景用户（每行一个，标签必选）</div>
        <div v-for="(u, i) in createForm.users" :key="i" class="mb-2 flex items-center gap-2">
          <span class="flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white"
                :style="{ background: i === 0 ? '#409EFF' : i === 1 ? '#67C23A' : '#8B5CF6' }">
            {{ userLetter(i) }}
          </span>
          <ElSelect v-model="u.tag" class="flex-1" placeholder="选择标签（必选）">
            <ElOption v-for="t in tagOptions" :key="t" :label="t" :value="t" />
          </ElSelect>
          <ElButton text type="danger" @click="createForm.users.splice(i, 1)">删除</ElButton>
        </div>
        <ElButton size="small" :disabled="createForm.users.length >= 26"
                  @click="createForm.users.push({ tag: '' })">＋ 添加用户</ElButton>
      </div>
      <template #footer>
        <ElButton @click="createOpen = false">取消</ElButton>
        <ElButton type="primary" :disabled="!canCreate" :loading="creating" @click="confirmCreate">
          创建并开始
        </ElButton>
      </template>
    </ElDialog>
  </Page>
</template>
