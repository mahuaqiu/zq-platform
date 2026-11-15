<!-- apps/web-ele/src/views/scenario/list.vue -->
<script setup lang="ts">
import type { Scenario } from '#/api/core/scenario';

import { onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';
import { useAccessStore } from '@vben/stores';

import {
  ElButton, ElCard, ElInput, ElMessage, ElMessageBox, ElPagination, ElTable,
  ElTableColumn, ElTag,
} from 'element-plus';

import {
  createScenarioApi, deleteScenarioApi, exportScenarioUrl, getScenarioListApi, startRecordApi,
  stopRecordApi,
} from '#/api/core/scenario';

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

function openCreate() {
  ElMessageBox.prompt('输入新场景名称', '新建录制场景', { inputValue: '' })
    .then(async ({ value }) => {
      // 一期简化：默认双用户(A/web, B/windows)直进工作台；设备池/标签配置二期细化
      const created = await createScenarioApi({
        name: value, namespace: 'Gamma',
        users_config: [{ user: 'A', tag: 'web' }, { user: 'B', tag: 'windows' }],
      });
      await startRecordApi(created.id);
      router.push(`/scenario/record/${created.id}`);
    })
    .catch(() => {});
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
  </Page>
</template>
