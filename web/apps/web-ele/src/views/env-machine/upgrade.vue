<script lang="ts" setup>
import type {
  BatchUpgradeParams,
  UpgradeConfig,
  UpgradePreviewResponse,
  UpgradeQueueItem,
} from '#/api/core/env-machine-upgrade';

import { computed, onMounted, ref } from 'vue';

import { Page } from '@vben/common-ui';

import {
  ElButton,
  ElDialog,
  ElInput,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
  ElTable,
  ElTableColumn,
} from 'element-plus';

import {
  batchUpgradeApi,
  getUpgradeConfigListApi,
  getUpgradePreviewApi,
  getUpgradeQueueApi,
  removeUpgradeQueueApi,
  updateUpgradeConfigApi,
} from '#/api/core/env-machine-upgrade';

import { useNamespaceStore } from './store';
import { countWaiting } from './upgrade-queue';

defineOptions({ name: 'EnvMachineUpgradePage' });

// 命名空间 Store
const namespaceStore = useNamespaceStore();

// 版本配置数据
const windowsConfig = ref<null | UpgradeConfig>(null);
const macConfig = ref<null | UpgradeConfig>(null);
const configLoading = ref(false);

// 批量升级筛选
const filterForm = ref({
  namespace: 'all',
  device_type: 'all',
  ip: '',
});

// 设备类型选项（含全部）
const DEVICE_TYPE_FILTER_OPTIONS = [
  { label: '全部', value: 'all' },
  { label: 'Windows', value: 'windows' },
  { label: 'Mac', value: 'mac' },
];

// 预览数据
const previewData = ref<null | UpgradePreviewResponse>(null);
const previewLoading = ref(false);
const selectedMachineIds = ref<string[]>([]);

// 升级队列数据
const queueData = ref<{ items: UpgradeQueueItem[]; total: number }>({
  items: [],
  total: 0,
});
const queueLoading = ref(false);

// 队列角标只数等待中的机器：列表里混着已完成/失败的记录，不能直接用 total
const waitingQueueCount = computed(() => countWaiting(queueData.value.items));

// 确认弹窗
const confirmDialogVisible = ref(false);
const upgradeLoading = ref(false);

// 可选机器列表（待升级 + 待队列）
const selectableMachines = computed(() => {
  if (!previewData.value) return [];
  return previewData.value.machines.filter(
    (m) => m.upgrade_status === '待升级' || m.upgrade_status === '待队列',
  );
});

// 全选状态计算
const isAllSelected = computed(() => {
  if (selectableMachines.value.length === 0) return false;
  return selectedMachineIds.value.length === selectableMachines.value.length;
});

// 半选状态
const isIndeterminate = computed(() => {
  const selectedLen = selectedMachineIds.value.length;
  const selectableLen = selectableMachines.value.length;
  return selectedLen > 0 && selectedLen < selectableLen;
});

// 加载配置
async function loadConfigs() {
  configLoading.value = true;
  try {
    const configs = await getUpgradeConfigListApi();
    for (const config of configs) {
      if (config.device_type === 'windows') {
        windowsConfig.value = config;
      } else if (config.device_type === 'mac') {
        macConfig.value = config;
      }
    }
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('加载配置失败:', error);
  } finally {
    configLoading.value = false;
  }
}

// 保存配置
async function saveConfig(
  config: null | UpgradeConfig,
  formData: { download_url: string; note: string; version: string },
) {
  if (!config) return;
  try {
    await updateUpgradeConfigApi(config.id, {
      version: formData.version,
      download_url: formData.download_url,
      note: formData.note,
    });
    ElMessage.success('保存成功');
    await loadConfigs();
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('保存配置失败:', error);
  }
}

// Windows 配置表单
const windowsForm = ref({
  version: '',
  download_url: '',
  note: '',
});

// Mac 配置表单
const macForm = ref({
  version: '',
  download_url: '',
  note: '',
});

// 加载预览
async function loadPreview() {
  previewLoading.value = true;
  try {
    const data = await getUpgradePreviewApi(
      filterForm.value.namespace === 'all'
        ? undefined
        : filterForm.value.namespace,
      filterForm.value.device_type === 'all'
        ? undefined
        : filterForm.value.device_type,
      filterForm.value.ip || undefined,
    );
    previewData.value = data;
    selectedMachineIds.value = [];
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('加载预览失败:', error);
  } finally {
    previewLoading.value = false;
  }
}

// 加载队列
async function loadQueue() {
  queueLoading.value = true;
  try {
    const data = await getUpgradeQueueApi();
    queueData.value = data;
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('加载队列失败:', error);
  } finally {
    queueLoading.value = false;
  }
}

// 全选切换
function handleSelectAllChange(event: Event) {
  const val = (event.target as HTMLInputElement).checked;
  selectedMachineIds.value = val
    ? selectableMachines.value.map((m) => m.id)
    : [];
}

// 单选切换
function handleCheckboxChange(machineId: string, event: Event) {
  const checked = (event.target as HTMLInputElement).checked;
  if (checked) {
    if (!selectedMachineIds.value.includes(machineId)) {
      selectedMachineIds.value.push(machineId);
    }
  } else {
    selectedMachineIds.value = selectedMachineIds.value.filter(
      (id) => id !== machineId,
    );
  }
}

// 判断是否可选（待升级或待队列）
function isSelectable(upgradeStatus: string): boolean {
  // 支持中文状态
  return upgradeStatus === '待升级' || upgradeStatus === '待队列';
}

// 打开确认弹窗
function openConfirmDialog() {
  if (selectedMachineIds.value.length === 0) {
    ElMessage.warning('请选择要升级的机器');
    return;
  }
  confirmDialogVisible.value = true;
}

// 执行批量升级
async function executeBatchUpgrade() {
  upgradeLoading.value = true;
  try {
    const params: BatchUpgradeParams = {
      machine_ids: selectedMachineIds.value,
    };
    const result = await batchUpgradeApi(params);

    // 查找失败详情（details 后端可能缺省）
    const failedDetails = (result.details ?? []).filter(
      (d) => d.status === 'failed',
    );

    if (result.failed_count > 0) {
      // 显示详细失败信息
      const failedMessages = failedDetails
        .map((d) => `${d.ip}: ${d.message}`)
        .join('\n');
      ElMessage.warning({
        message: `升级完成，但有 ${result.failed_count} 台失败:\n${failedMessages}`,
        duration: 5000,
      });
    } else {
      ElMessage.success(
        `升级成功：${result.upgraded_count} 台已升级，${result.waiting_count} 台待队列`,
      );
    }

    confirmDialogVisible.value = false;
    await loadPreview();
    await loadQueue();
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('升级失败:', error);
  } finally {
    upgradeLoading.value = false;
  }
}

// 移除队列项
async function handleRemoveQueue(item: UpgradeQueueItem) {
  ElMessageBox.confirm(`确定移除队列项 "${item.ip}" 吗？`, '确认', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'warning',
  })
    .then(async () => {
      try {
        await removeUpgradeQueueApi(item.id);
        ElMessage.success('移除成功');
        await loadQueue();
      } catch (error) {
        // 错误提示由请求层全局拦截器统一弹出
        console.error('移除队列项失败:', error);
      }
    })
    .catch(() => {
      // 用户取消或关闭确认框时静默，避免 Unhandled rejection
    });
}

// 获取升级状态标签样式
function getUpgradeStatusStyle(status: string): { bg: string; color: string } {
  const styleMap: Record<string, { bg: string; color: string }> = {
    待升级: { bg: '#fff7e6', color: '#faad14' },
    已最新: { bg: '#f6ffed', color: '#52c41a' },
    待队列: { bg: '#f9f0ff', color: '#722ed1' },
    离线: { bg: '#fff1f0', color: '#ff4d4f' },
    升级中: { bg: '#e6f7ff', color: '#1890ff' },
    下发中: { bg: '#e6f7ff', color: '#1890ff' },
    失败: { bg: '#fff1f0', color: '#ff4d4f' },
    已完成: { bg: '#f6ffed', color: '#52c41a' },
    upgradable: { bg: '#fff7e6', color: '#faad14' },
    latest: { bg: '#f6ffed', color: '#52c41a' },
    waiting: { bg: '#f9f0ff', color: '#722ed1' },
    offline: { bg: '#fff1f0', color: '#ff4d4f' },
    upgrading: { bg: '#e6f7ff', color: '#1890ff' },
    processing: { bg: '#e6f7ff', color: '#1890ff' },
    failed: { bg: '#fff1f0', color: '#ff4d4f' },
    completed: { bg: '#f6ffed', color: '#52c41a' },
  };
  return styleMap[status] || { bg: '#f5f5f5', color: '#666' };
}

// 获取状态文本
function getStatusText(status: string): string {
  const textMap: Record<string, string> = {
    online: '在线',
    using: '使用中',
    upgrading: '升级中',
    offline: '离线',
  };
  return textMap[status] || status;
}

// 获取升级状态文本
function getUpgradeStatusText(status: string): string {
  const textMap: Record<string, string> = {
    upgradable: '待升级',
    latest: '已最新',
    waiting: '待队列',
    offline: '离线',
    upgrading: '升级中',
  };
  return textMap[status] || status;
}

// 获取队列状态文本
function getQueueStatusText(status: string): string {
  const textMap: Record<string, string> = {
    waiting: '等待中',
    processing: '下发中',
    completed: '已完成',
    failed: '失败',
  };
  return textMap[status] || status;
}

// 重置筛选
function handleReset() {
  filterForm.value = { namespace: 'all', device_type: 'all', ip: '' };
  loadPreview();
}

// 初始化
onMounted(async () => {
  // 加载命名空间配置
  await namespaceStore.loadNamespaceConfig();
  // 加载升级配置
  await loadConfigs();
  // 同步表单数据
  if (windowsConfig.value) {
    windowsForm.value = {
      version: windowsConfig.value.version,
      download_url: windowsConfig.value.download_url,
      note: windowsConfig.value.note || '',
    };
  }
  if (macConfig.value) {
    macForm.value = {
      version: macConfig.value.version,
      download_url: macConfig.value.download_url,
      note: macConfig.value.note || '',
    };
  }
  await loadPreview();
  await loadQueue();
});
</script>

<template>
  <Page auto-content-height>
    <div class="upgrade-page">
      <!-- 版本配置区 -->
      <div class="config-card">
        <div class="card-header">
          <span class="card-title">📦 版本配置</span>
        </div>
        <div class="card-body">
          <div class="config-row">
            <!-- Windows 配置 -->
            <div class="config-item">
              <div class="config-tag config-tag-windows">Windows</div>
              <div class="config-form">
                <div class="config-field">
                  <label class="config-label">目标版本</label>
                  <ElInput
                    v-model="windowsForm.version"
                    placeholder="时间戳格式"
                  />
                </div>
                <div class="config-field">
                  <label class="config-label">下载地址</label>
                  <ElInput
                    v-model="windowsForm.download_url"
                    placeholder="安装包下载地址"
                  />
                </div>
                <div class="config-field">
                  <label class="config-label">备注</label>
                  <ElInput v-model="windowsForm.note" placeholder="版本说明" />
                </div>
                <ElButton
                  type="success"
                  class="save-btn"
                  @click="saveConfig(windowsConfig, windowsForm)"
                >
                  保存配置
                </ElButton>
              </div>
            </div>

            <!-- Mac 配置 -->
            <div class="config-item">
              <div class="config-tag config-tag-mac">Mac</div>
              <div class="config-form">
                <div class="config-field">
                  <label class="config-label">目标版本</label>
                  <ElInput v-model="macForm.version" placeholder="时间戳格式" />
                </div>
                <div class="config-field">
                  <label class="config-label">下载地址</label>
                  <ElInput
                    v-model="macForm.download_url"
                    placeholder="安装包下载地址"
                  />
                </div>
                <div class="config-field">
                  <label class="config-label">备注</label>
                  <ElInput v-model="macForm.note" placeholder="版本说明" />
                </div>
                <ElButton
                  type="success"
                  class="save-btn"
                  @click="saveConfig(macConfig, macForm)"
                >
                  保存配置
                </ElButton>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 批量升级区 -->
      <div class="upgrade-card">
        <div class="card-header">
          <span class="card-title">🚀 批量升级</span>
        </div>
        <div class="card-body">
          <!-- 筛选条件 -->
          <div class="filter-row">
            <div class="filter-item">
              <label class="filter-label">设备类别:</label>
              <ElSelect v-model="filterForm.namespace" style="width: 150px">
                <ElOption
                  v-for="opt in namespaceStore.namespaceOptionsWithAll"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </ElSelect>
            </div>
            <div class="filter-item">
              <label class="filter-label">设备类型:</label>
              <ElSelect v-model="filterForm.device_type" style="width: 120px">
                <ElOption
                  v-for="opt in DEVICE_TYPE_FILTER_OPTIONS"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </ElSelect>
            </div>
            <div class="filter-item">
              <label class="filter-label">IP地址:</label>
              <ElInput
                v-model="filterForm.ip"
                placeholder="输入IP模糊匹配"
                clearable
                style="width: 160px"
              />
            </div>
            <ElButton type="primary" @click="loadPreview">查询预览</ElButton>
          </div>

          <!-- 统计信息 -->
          <div class="stats-row" v-if="previewData">
            <span class="stats-item stats-primary"
              ><strong>可升级:</strong>
              {{ previewData.upgradable_count }}台</span
            >
            <span class="stats-item stats-warning"
              ><strong>使用中(待队列):</strong>
              {{ previewData.waiting_count }}台</span
            >
            <span class="stats-item stats-success"
              ><strong>已最新:</strong> {{ previewData.latest_count }}台</span
            >
            <span class="stats-item stats-danger"
              ><strong>离线:</strong> {{ previewData.offline_count }}台</span
            >
          </div>

          <!-- 机器列表 -->
          <div class="table-wrapper">
            <ElTable
              :data="previewData?.machines || []"
              v-loading="previewLoading"
              border
              stripe
              class="preview-table"
            >
              <ElTableColumn :width="100" label="选择">
                <template #header>
                  <div class="select-header">
                    <input
                      type="checkbox"
                      class="native-checkbox"
                      :checked="isAllSelected"
                      :indeterminate.prop="isIndeterminate"
                      @change="handleSelectAllChange"
                    />
                    <span class="select-label">全选</span>
                  </div>
                </template>
                <template #default="{ row }">
                  <input
                    type="checkbox"
                    class="native-checkbox"
                    :checked="selectedMachineIds.includes(row.id)"
                    :disabled="!isSelectable(row.upgrade_status)"
                    @change="handleCheckboxChange(row.id, $event)"
                  />
                </template>
              </ElTableColumn>
              <ElTableColumn prop="ip" label="IP地址" min-width="140">
                <template #default="{ row }">
                  <code class="ip-code">{{ row.ip }}</code>
                </template>
              </ElTableColumn>
              <ElTableColumn
                prop="device_type"
                label="设备类型"
                min-width="100"
              >
                <template #default="{ row }">
                  {{
                    row.device_type === 'windows'
                      ? 'Windows'
                      : row.device_type === 'mac'
                        ? 'Mac'
                        : row.device_type === 'harmony_mobile'
                          ? '鸿蒙移动'
                          : '鸿蒙 PC'
                  }}
                </template>
              </ElTableColumn>
              <ElTableColumn prop="version" label="当前版本" min-width="120">
                <template #default="{ row }">
                  <span
                    :class="{ 'version-old': row.upgrade_status === '待升级' }"
                  >
                    {{ row.version || '-' }}
                  </span>
                </template>
              </ElTableColumn>
              <ElTableColumn prop="status" label="状态" min-width="80">
                <template #default="{ row }">
                  <span :class="`status-${row.status}`">{{
                    getStatusText(row.status)
                  }}</span>
                </template>
              </ElTableColumn>
              <ElTableColumn
                prop="upgrade_status"
                label="升级状态"
                min-width="100"
              >
                <template #default="{ row }">
                  <span
                    class="upgrade-status-tag"
                    :style="{
                      background: getUpgradeStatusStyle(row.upgrade_status).bg,
                      color: getUpgradeStatusStyle(row.upgrade_status).color,
                    }"
                  >
                    {{ getUpgradeStatusText(row.upgrade_status) }}
                  </span>
                </template>
              </ElTableColumn>
            </ElTable>
          </div>

          <!-- 操作按钮 -->
          <div class="action-row">
            <ElButton type="primary" @click="openConfirmDialog">
              批量升级选中的机器 ({{ selectedMachineIds.length }}台)
            </ElButton>
            <ElButton class="reset-btn" @click="handleReset">重置筛选</ElButton>
          </div>
        </div>
      </div>

      <!-- 升级队列区 -->
      <div class="queue-card">
        <div class="card-header card-header-flex">
          <span class="card-title">📋 升级队列</span>
          <span class="queue-badge">等待: {{ waitingQueueCount }}台</span>
        </div>
        <div class="card-body">
          <div class="table-wrapper">
            <ElTable
              :data="queueData.items"
              v-loading="queueLoading"
              border
              stripe
              class="queue-table"
            >
              <ElTableColumn prop="ip" label="IP地址" min-width="140">
                <template #default="{ row }">
                  <code class="ip-code">{{ row.ip }}</code>
                </template>
              </ElTableColumn>
              <ElTableColumn
                prop="device_type"
                label="设备类型"
                min-width="100"
              >
                <template #default="{ row }">
                  {{
                    row.device_type === 'windows'
                      ? 'Windows'
                      : row.device_type === 'mac'
                        ? 'Mac'
                        : row.device_type === 'harmony_mobile'
                          ? '鸿蒙移动'
                          : '鸿蒙 PC'
                  }}
                </template>
              </ElTableColumn>
              <ElTableColumn
                prop="target_version"
                label="目标版本"
                min-width="120"
              />
              <ElTableColumn
                prop="created_at"
                label="入队时间"
                min-width="160"
              />
              <ElTableColumn prop="status" label="状态" min-width="80">
                <template #default="{ row }">
                  <span
                    class="upgrade-status-tag"
                    :style="{
                      background: getUpgradeStatusStyle(row.status).bg,
                      color: getUpgradeStatusStyle(row.status).color,
                    }"
                  >
                    {{ getQueueStatusText(row.status) }}
                  </span>
                </template>
              </ElTableColumn>
              <ElTableColumn label="操作" min-width="80">
                <template #default="{ row }">
                  <a
                    class="remove-link"
                    @click="handleRemoveQueue(row)"
                    v-if="row.status === 'waiting'"
                    >移除队列</a
                  >
                  <span v-else class="disabled-link">-</span>
                </template>
              </ElTableColumn>
            </ElTable>
          </div>
        </div>
      </div>

      <!-- 确认弹窗 -->
      <ElDialog
        v-model="confirmDialogVisible"
        width="420px"
        class="upgrade-confirm-dialog"
        :show-title="false"
        :close-on-click-modal="false"
      >
        <!-- 弹窗包装容器 -->
        <div class="dialog-box">
          <!-- 头部 -->
          <div class="dialog-header">
            <div class="dialog-icon">
              <svg viewBox="0 0 24 24" width="24" height="24">
                <path
                  fill="#fff"
                  d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"
                />
              </svg>
            </div>
            <div class="dialog-title">确认批量升级</div>
          </div>

          <!-- 内容 -->
          <div class="dialog-body">
            <p class="dialog-desc">
              即将对选中的设备执行升级操作，升级过程中设备将暂时不可用。
            </p>

            <div class="count-card">
              <div class="count-number">{{ selectedMachineIds.length }}</div>
              <div class="count-label">台机器待升级</div>
            </div>

            <div class="warning-box">
              <svg
                class="warning-icon"
                viewBox="0 0 24 24"
                width="20"
                height="20"
              >
                <path
                  fill="#fa8c16"
                  d="M12 2L1 21h22L12 2zm0 3.99L19.53 19H4.47L12 5.99zM11 10v4h2v-4h-2zm0 6v2h2v-2h-2z"
                />
              </svg>
              <span class="warning-text"
                >升级期间机器将暂停服务，请确保不影响正在进行的任务</span
              >
            </div>
          </div>

          <!-- 底部 -->
          <div class="dialog-footer">
            <ElButton class="btn-cancel" @click="confirmDialogVisible = false">
              取消
            </ElButton>
            <ElButton
              class="btn-confirm"
              :loading="upgradeLoading"
              @click="executeBatchUpgrade"
            >
              确认升级
            </ElButton>
          </div>
        </div>
      </ElDialog>
    </div>
  </Page>
</template>

<style scoped>
.upgrade-page {
  min-height: 100%;
  padding: 20px;
  font-family:
    -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue',
    Arial, sans-serif;
  font-size: 13px;
  background: #f5f5f5;
}

/* 卡片通用样式 */
.config-card,
.upgrade-card,
.queue-card {
  margin-bottom: 16px;
  background: #fff;
  border: 1px solid #e8e8e8;
  border-radius: 8px;
}

.card-header {
  padding: 16px 16px 8px;
  border-bottom: 1px solid #eee;
}

.card-header-flex {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 12px;
}

.card-title {
  font-size: 14px;
  font-weight: 500;
  color: #333;
}

.card-body {
  padding: 16px;
}

/* 版本配置区 */
.config-row {
  display: flex;
  gap: 24px;
}

.config-item {
  flex: 1;
  padding: 12px;
  background: #fafafa;
  border: 1px solid #d9d9d9;
  border-radius: 6px;
}

.config-tag {
  display: inline-block;
  padding: 2px 6px;
  margin-bottom: 8px;
  font-size: 11px;
  color: #fff;
  border-radius: 4px;
}

.config-tag-windows {
  background: #1890ff;
}

.config-tag-mac {
  background: #722ed1;
}

.config-form {
  margin-top: 8px;
}

.config-field {
  margin-bottom: 8px;
}

.config-label {
  display: block;
  margin-bottom: 4px;
  font-size: 12px;
  color: #666;
}

/* Element Plus Input 统一字体 */
.config-field :deep(.el-input__inner) {
  font-size: 13px;
}

.save-btn {
  width: 100%;
  margin-top: 8px;
  color: #fff !important;
  background: #52c41a !important;
  border-color: #52c41a !important;
}

.save-btn:hover {
  background: #73d13d !important;
  border-color: #73d13d !important;
}

/* 筛选条件 */
.filter-row {
  display: flex;
  gap: 16px;
  align-items: center;
  padding: 12px;
  margin-bottom: 16px;
  background: #fafafa;
  border-radius: 4px;
}

.filter-item {
  display: flex;
  align-items: center;
}

.filter-label {
  margin-right: 8px;
  font-size: 12px;
  color: #666;
}

/* Element Plus Select 统一字体 */
.filter-item :deep(.el-input__inner) {
  font-size: 13px;
}

/* 统计信息 */
.stats-row {
  display: flex;
  gap: 16px;
  padding: 8px 12px;
  margin-bottom: 12px;
  background: #e6f7ff;
  border: 1px solid #91d5ff;
  border-radius: 4px;
}

.stats-item {
  font-size: 13px;
}

.stats-primary {
  color: #1890ff;
}

.stats-warning {
  color: #faad14;
}

.stats-success {
  color: #52c41a;
}

.stats-danger {
  color: #ff4d4f;
}

/* 表格 */
.table-wrapper {
  overflow: hidden;
  border: 1px solid #e8e8e8;
  border-radius: 4px;
}

.preview-table,
.queue-table {
  font-size: 13px;
}

/* 表头样式 - 强制覆盖 */
.preview-table :deep(th.el-table__cell),
.queue-table :deep(th.el-table__cell),
.preview-table :deep(.el-table__header th),
.queue-table :deep(.el-table__header th) {
  padding: 10px !important;
  font-size: 13px !important;
  font-weight: 600 !important;
  color: #000 !important;
  background: #fafafa !important;
  border-right: 1px solid #e8e8e8 !important;
  border-bottom: 1px solid #e8e8e8 !important;
}

/* 表格单元格样式 */
.preview-table :deep(td.el-table__cell),
.queue-table :deep(td.el-table__cell) {
  padding: 10px !important;
  font-size: 13px !important;
  font-weight: 400 !important;
  color: #333 !important;
  border-right: 1px solid #e8e8e8 !important;
}

/* 斑马纹交替背景 */
.preview-table :deep(.el-table__row--striped td.el-table__cell),
.queue-table :deep(.el-table__row--striped td.el-table__cell) {
  background: #fafafa !important;
}

/* 鼠标悬停样式 */
.preview-table :deep(.el-table__row:hover td.el-table__cell),
.queue-table :deep(.el-table__row:hover td.el-table__cell) {
  background: #f5f5f5 !important;
}

.select-header {
  display: flex;
  gap: 8px;
  align-items: center;
  white-space: nowrap;
}

.native-checkbox {
  width: 14px;
  height: 14px;
  accent-color: #1890ff;
  cursor: pointer;
}

.native-checkbox:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.select-label {
  font-size: 12px;
  font-weight: 500;
  color: #1890ff;
}

.ip-code {
  padding: 2px 4px;
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
  background: #f5f5f5;
  border-radius: 2px;
}

/* 状态颜色 */
.status-online {
  color: #52c41a;
}

.status-using {
  color: #e6a23c;
}

.status-upgrading {
  color: #722ed1;
}

.status-offline {
  color: #ff4d4f;
}

/* 版本颜色 */
.version-old {
  color: #ff4d4f;
}

/* 升级状态标签 */
.upgrade-status-tag {
  display: inline-block;
  padding: 2px 6px;
  font-size: 12px;
  border-radius: 4px;
}

/* 操作按钮 */
.action-row {
  display: flex;
  gap: 12px;
  margin-top: 12px;
}

.reset-btn {
  color: #333;
  background: #fff;
  border: 1px solid #d9d9d9;
}

/* 升级队列 */
.queue-badge {
  padding: 2px 8px;
  font-size: 12px;
  color: #fff;
  background: #722ed1;
  border-radius: 10px;
}

.remove-link {
  color: #ff4d4f;
  cursor: pointer;
}

.remove-link:hover {
  text-decoration: underline;
}

.disabled-link {
  color: #999;
}

/* 确认弹窗 - overlay 透明 */
.upgrade-confirm-dialog :deep(.el-overlay-dialog) {
  background: transparent !important;
}

/* 弹窗包装容器 - 控制整体样式 */
.dialog-box {
  overflow: hidden;
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 20px 60px rgb(0 0 0 / 15%);
}

/* 弹窗头部 */
.dialog-header {
  position: relative;
  padding: 24px 24px 20px;
  background: linear-gradient(135deg, #1890ff 0%, #096dd9 100%);
}

.dialog-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  margin-bottom: 12px;
  background: rgb(255 255 255 / 15%);
  border-radius: 50%;
}

.dialog-title {
  font-size: 18px;
  font-weight: 600;
  color: #fff;
  letter-spacing: 0.5px;
}

/* 弹窗内容 */
.dialog-body {
  padding: 24px;
}

.dialog-desc {
  margin-bottom: 16px;
  font-size: 14px;
  line-height: 1.6;
  color: #595959;
}

/* 数量卡片 */
.count-card {
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 16px 20px;
  margin-bottom: 16px;
  background: linear-gradient(135deg, #e6f7ff 0%, #bae7ff 100%);
  border: 1px solid #91d5ff;
  border-radius: 10px;
}

.count-number {
  font-family: 'SF Pro Display', 'Segoe UI', sans-serif;
  font-size: 32px;
  font-weight: 700;
  color: #1890ff;
  letter-spacing: -1px;
}

.count-label {
  font-size: 14px;
  font-weight: 500;
  color: #1890ff;
}

/* 警告提示 */
.warning-box {
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 12px 16px;
  background: #fff7e6;
  border: 1px solid #ffd591;
  border-radius: 8px;
}

.warning-icon {
  width: 20px;
  height: 20px;
}

.warning-text {
  font-size: 13px;
  line-height: 1.5;
  color: #d48806;
}

/* 弹窗底部 */
.dialog-footer {
  display: flex;
  gap: 12px;
  justify-content: flex-end;
  padding: 16px 24px;
  background: #fafafa;
}

.btn-cancel {
  padding: 10px 24px;
  font-size: 14px;
  color: #595959;
  background: #fff;
  border: 1px solid #d9d9d9;
  border-radius: 6px;
  transition: all 0.2s;
}

.btn-cancel:hover {
  color: #1890ff;
  background: #fff;
  border-color: #1890ff;
}

.btn-confirm {
  padding: 10px 28px;
  font-size: 14px;
  font-weight: 500;
  color: #fff !important;
  background: linear-gradient(135deg, #1890ff 0%, #096dd9 100%) !important;
  border: none !important;
  border-radius: 6px;
  box-shadow: 0 2px 8px rgb(24 144 255 / 30%);
  transition: all 0.2s;
}

.btn-confirm:hover {
  background: linear-gradient(135deg, #1890ff 0%, #096dd9 100%) !important;
  box-shadow: 0 4px 12px rgb(24 144 255 / 40%);
  transform: translateY(-1px);
}
</style>

<!-- 全局样式：Dialog 通过 teleport 渲染到 body 下，scoped 样式无法穿透 -->
<style>
.el-dialog.upgrade-confirm-dialog {
  padding: 0 !important;
  overflow: hidden !important;
  background: transparent !important;
  border: none !important;
  border-radius: 12px !important;
  box-shadow: none !important;
}

.el-dialog.upgrade-confirm-dialog .el-dialog__header {
  display: none !important;
}

.el-dialog.upgrade-confirm-dialog .el-dialog__headerbtn {
  display: none !important;
}

.el-dialog.upgrade-confirm-dialog .el-dialog__body {
  padding: 0 !important;
  background: transparent !important;
  border: none !important;
}

.el-dialog.upgrade-confirm-dialog .el-dialog__footer {
  padding: 0 !important;
  border: none !important;
}
</style>
