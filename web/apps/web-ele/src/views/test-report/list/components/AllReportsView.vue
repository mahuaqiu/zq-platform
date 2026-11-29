<script lang="ts" setup>
import type { TestReportListItem } from '#/api/core/test-report';

import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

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

import {
  formatCompareChange,
  formatExecuteTime,
  getCompareClass,
  getPassRateClass,
} from '../utils';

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
    <div class="toolbar">
      <ElInput
        v-model="searchTaskName"
        placeholder="搜索任务名称"
        clearable
        class="toolbar-input"
        @keyup.enter="handleSearch"
      />
      <ElButton type="primary" @click="handleSearch">查询</ElButton>
      <ElButton @click="handleReset">重置</ElButton>
      <span class="toolbar-total">共 {{ total }} 份报告</span>
    </div>

    <ElTable :data="tableData" v-loading="loading" class="report-table">
      <ElTableColumn
        prop="taskName"
        label="任务名称"
        min-width="200"
        show-overflow-tooltip
      />
      <ElTableColumn prop="executeTime" label="执行时间" min-width="140">
        <template #default="{ row }">
          {{ formatExecuteTime(row.executeTime) }}
        </template>
      </ElTableColumn>
      <ElTableColumn prop="passRate" label="通过率" min-width="150">
        <template #default="{ row }">
          <div class="rate-cell">
            <div class="rate-bar">
              <div
                class="rate-bar-inner"
                :class="getPassRateClass(row.passRate)"
                :style="{
                  width: `${Math.min(100, Number.parseFloat(row.passRate) || 0)}%`,
                }"
              ></div>
            </div>
            <span :class="getPassRateClass(row.passRate)">{{
              row.passRate
            }}</span>
          </div>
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
          <span class="compare" :class="getCompareClass(row.compareChange)">
            {{ formatCompareChange(row.compareChange) }}
          </span>
        </template>
      </ElTableColumn>
      <ElTableColumn label="操作" min-width="120" align="center">
        <template #default="{ row }">
          <ElButton link type="primary" @click="handleViewDetail(row)">
            详情
          </ElButton>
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
  padding: 16px 20px;
  background: var(--el-bg-color);
  border-radius: 10px;
  box-shadow: var(--el-box-shadow-light);
}

.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  padding-bottom: 14px;
}

.toolbar-input {
  width: 220px;
}

.toolbar-total {
  margin-left: auto;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.report-table {
  --el-table-border-color: var(--el-border-color-lighter);
}

.rate-cell {
  display: flex;
  gap: 6px;
  align-items: center;
}

.rate-bar {
  width: 64px;
  height: 6px;
  overflow: hidden;
  background: var(--el-fill-color);
  border-radius: 99px;
}

.rate-bar-inner {
  height: 100%;
  border-radius: 99px;
}

.rate-bar-inner.is-success {
  background: var(--el-color-success);
}

.rate-bar-inner.is-warning {
  background: var(--el-color-warning);
}

.rate-cell .is-success {
  color: var(--el-color-success);
  font-weight: 600;
}

.rate-cell .is-warning {
  color: var(--el-color-warning);
  font-weight: 600;
}

.compare.is-danger {
  color: var(--el-color-danger);
}

.compare.is-success {
  color: var(--el-color-success);
}

.compare.is-muted {
  color: var(--el-text-color-secondary);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
