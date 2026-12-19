<script lang="ts" setup>
import type { TestReportListItem } from '#/api/core/test-report';

import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Search } from '@element-plus/icons-vue';
import {
  ElButton,
  ElInput,
  ElMessage,
  ElMessageBox,
  ElPagination,
  ElTable,
  ElTableColumn,
  ElTag,
} from 'element-plus';

import { deleteReportApi, getReportListApi } from '#/api/core/test-report';

import { formatExecuteTime } from '../utils';
import CompareBadge from './CompareBadge.vue';
import PassRateCell from './PassRateCell.vue';

defineOptions({ name: 'AllReportsView' });

const router = useRouter();

const tableData = ref<TestReportListItem[]>([]);
const total = ref(0);
const loading = ref(false);
const currentPage = ref(1);
const pageSize = ref(20);
const searchTaskName = ref('');

async function loadData() {
  loading.value = true;
  try {
    const res = await getReportListApi({
      page: currentPage.value,
      pageSize: pageSize.value,
      taskName: searchTaskName.value || undefined,
    });
    tableData.value = res.items || [];
    total.value = res.total || 0;
  } finally {
    loading.value = false;
  }
}

function handleSearch() {
  currentPage.value = 1;
  loadData();
}

function handleReset() {
  searchTaskName.value = '';
  currentPage.value = 1;
  loadData();
}

function handlePageChange(page: number) {
  currentPage.value = page;
  loadData();
}

function handleSizeChange(size: number) {
  pageSize.value = size;
  currentPage.value = 1;
  loadData();
}

function handleViewDetail(row: TestReportListItem) {
  router.push(`/test-report/detail/${row.taskProjectID}`);
}

async function handleDelete(row: TestReportListItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除报告「${row.taskName}」吗？删除后将无法恢复。`,
      '删除确认',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' },
    );
    await deleteReportApi(row.id);
    ElMessage.success('删除成功');
    loadData();
  } catch (error) {
    if (error !== 'cancel') console.error('删除失败:', error);
  }
}

onMounted(() => {
  loadData();
});
</script>

<template>
  <div class="all-reports">
    <!-- 搜索合并成单行 -->
    <div class="toolbar">
      <ElInput
        v-model="searchTaskName"
        placeholder="搜索任务名称…"
        clearable
        class="toolbar-input"
        :prefix-icon="Search"
        @keyup.enter="handleSearch"
      />
      <ElButton type="primary" @click="handleSearch">查询</ElButton>
      <ElButton @click="handleReset">重置</ElButton>
      <span class="toolbar-total">共 {{ total }} 份报告 · 覆盖全部历史</span>
    </div>

    <ElTable :data="tableData" v-loading="loading" class="report-table">
      <ElTableColumn
        prop="taskName"
        label="任务名称"
        min-width="200"
        show-overflow-tooltip
      />
      <ElTableColumn
        prop="executeTotal"
        label="执行总数"
        min-width="90"
        align="center"
      >
        <template #default="{ row }">{{ row.executeTotal }}</template>
      </ElTableColumn>
      <ElTableColumn prop="executeTime" label="执行时间" min-width="140">
        <template #default="{ row }">
          {{ formatExecuteTime(row.executeTime) }}
        </template>
      </ElTableColumn>
      <ElTableColumn prop="passRate" label="通过率" min-width="150">
        <template #default="{ row }">
          <PassRateCell :rate="row.passRate" />
        </template>
      </ElTableColumn>
      <ElTableColumn
        prop="failTotal"
        label="失败"
        min-width="90"
        align="center"
      >
        <template #default="{ row }">
          <ElTag :type="row.failTotal > 0 ? 'danger' : 'success'" size="small">
            {{ row.failTotal }}
          </ElTag>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="rounds" label="轮次" min-width="70" align="center">
        <template #default="{ row }">{{ row.rounds ?? '--' }}</template>
      </ElTableColumn>
      <ElTableColumn
        prop="compareChange"
        label="同比"
        min-width="90"
        align="center"
      >
        <template #default="{ row }">
          <CompareBadge :change="row.compareChange" />
        </template>
      </ElTableColumn>
      <ElTableColumn label="操作" min-width="120" align="center">
        <template #default="{ row }">
          <ElButton link type="primary" @click="handleViewDetail(row)">
            详情
          </ElButton>
          <span class="action-divider"></span>
          <ElButton link type="danger" @click="handleDelete(row)">
            删除
          </ElButton>
        </template>
      </ElTableColumn>
    </ElTable>

    <div class="pagination">
      <ElPagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50, 100]"
        layout="total, sizes, prev, pager, next, jumper"
        @current-change="handlePageChange"
        @size-change="handleSizeChange"
      />
    </div>
  </div>
</template>

<style scoped>
.all-reports {
  overflow: hidden;
  background: var(--el-bg-color);
  border-radius: 10px;
  box-shadow: var(--el-box-shadow-light);
}

.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 10px 14px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.toolbar-input {
  width: 220px;
}

.toolbar-total {
  margin-left: auto;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}

/* 操作列"详情 | 删除"中间的竖线 */
.action-divider {
  display: inline-block;
  width: 1px;
  height: 12px;
  margin: 0 8px;
  vertical-align: middle;
  background: var(--el-border-color);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding: 8px 14px;
}
</style>
