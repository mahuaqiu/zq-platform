<script lang="ts" setup>
import type { ExtraMessageGroup } from './modules/common';
import type { DeviceType } from './types';

import type {
  EnvMachine,
  EnvMachineUpdateParams,
} from '#/api/core/env-machine';

import { computed, nextTick, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';

import { ArrowDown, Grid } from '@element-plus/icons-vue';
import {
  ElButton,
  ElDialog,
  ElDropdown,
  ElDropdownItem,
  ElDropdownMenu,
  ElForm,
  ElFormItem,
  ElIcon,
  ElInput,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElPagination,
  ElSelect,
  ElTable,
  ElTableColumn,
  ElTooltip,
} from 'element-plus';

import {
  batchDeleteEnvMachineApi,
  batchDisableEnvMachineApi,
  batchEnableEnvMachineApi,
  batchImportVirtualDevicesApi,
  deleteEnvMachineApi,
  downloadImportTemplateApi,
  getEnvMachineListApi,
  updateEnvMachineApi,
} from '#/api/core/env-machine';
import CodeEditor from '#/components/zq-form/code-editor/code-editor.vue';

import LogDialogV2 from './LogDialogV2.vue';
import {
  buildEnableBlockMessage,
  buildExtraMessageGroups,
  formatExtraMessage,
  getMissingExtraMessageTags,
  getStatusClass,
  getStatusText,
  parseExtraMessage,
} from './modules/common';
import DeviceTypeLabel from './modules/DeviceTypeLabel.vue';
import { useNamespaceStore } from './store';
import { DEVICE_TYPE_OPTIONS, supportsWorkerLog } from './types';

defineOptions({ name: 'EnvMachineList' });

const router = useRouter();

// 命名空间 Store
const namespaceStore = useNamespaceStore();

// 数据
const tableData = ref<EnvMachine[]>([]);
const total = ref(0);
const loading = ref(false);
const currentPage = ref(1);
const pageSize = ref(20);
const selectedRows = ref<EnvMachine[]>([]); // 选中的行
const tableRef = ref(); // 表格实例
const selectedIds = ref<Set<string>>(new Set()); // 跨分页选中的 ID
const selectedMachinesMap = ref<Map<string, EnvMachine>>(new Map()); // 跨分页选中的设备信息

// 篮选条件
const searchForm = ref({
  namespace: '', // 默认全部
  device_type: '',
  ip: '',
  mark: '',
  extra_message: '',
  available: undefined as boolean | undefined,
  note: '',
});

// 弹窗
const dialogVisible = ref(false);
const dialogLoading = ref(false);
const isEdit = ref(false);
const editId = ref('');

// 表单数据
const formData = ref({
  ip: '',
  device_sn: '',
  note: '',
  mark: '',
  available: false,
  extra_message_raw: '',
  device_type: '', // 设备类型，用于判断是否为 Linux 设备
});

// JSON 格式错误提示
const jsonError = ref('');

// 日志弹窗
const logDialogVisible = ref(false);
const logMachineId = ref('');
const logMachineIp = ref('');
const logMachinePort = ref('');

// 导入弹窗
const importDialogVisible = ref(false);
const importLoading = ref(false);
const importFile = ref<File | null>(null);
const importFileInputRef = ref<HTMLInputElement | null>(null); // 文件输入框引用
const importResult = ref<null | {
  failed_items: Array<{ reason: string; row: number }>;
  success_count: number;
}>(null);

// 打开日志弹窗
function handleViewLogs(row: EnvMachine) {
  logMachineId.value = row.id;
  logMachineIp.value = row.ip || row.id;
  logMachinePort.value = row.port || '';
  logDialogVisible.value = true;
}

// 为每台设备打开独立文件管理弹窗(同「远程」模式),设备列表页面保持原样。
function handleFiles(row: EnvMachine) {
  const url = router.resolve({
    name: 'DeviceFilesWindow',
    params: { deviceId: row.id },
    query: { remotePopup: '1' },
  }).href;
  const popup = window.open(
    url,
    `device-files-${row.id}`,
    'popup=yes,width=1200,height=860,resizable=yes,scrollbars=yes',
  );
  if (!popup) {
    ElMessage.error('窗口被浏览器拦截,请允许本站弹出窗口后重试');
    return;
  }
  popup.focus();
}

// 为每台设备打开独立浏览器弹窗，设备列表页面保持原样。
function handleDebug(row: EnvMachine) {
  const url = router.resolve({
    name: 'DeviceDebugWindow',
    params: { deviceId: row.id },
    query: { remotePopup: '1' },
  }).href;
  const popup = window.open(
    url,
    `remote-device-${row.id}`,
    'popup=yes,width=1600,height=1000,resizable=yes,scrollbars=yes',
  );
  if (!popup) {
    ElMessage.error('远程窗口被浏览器拦截，请允许本站弹出窗口后重试');
    return;
  }
  popup.focus();
}

// 验证 JSON 格式（解析与空格清理统一走 modules/common）
function validateJson(): null | Record<string, any> {
  const parsed = parseExtraMessage(formData.value.extra_message_raw);
  jsonError.value = parsed === null ? 'JSON 格式不正确，请检查格式' : '';
  return parsed;
}

// 加载数据
async function loadData() {
  loading.value = true;
  try {
    const res = await getEnvMachineListApi({
      namespace: searchForm.value.namespace || undefined, // 空则不传
      device_type: searchForm.value.device_type || undefined,
      ip: searchForm.value.ip || undefined,
      mark: searchForm.value.mark || undefined,
      extra_message: searchForm.value.extra_message || undefined,
      available: searchForm.value.available,
      note: searchForm.value.note || undefined,
      page: currentPage.value,
      page_size: pageSize.value,
    });
    tableData.value = res.items || [];
    total.value = res.total || 0;
    // 跨分页选中：恢复选中状态
    await nextTick();
    if (tableRef.value) {
      tableData.value.forEach((row) => {
        if (selectedIds.value.has(row.id)) {
          tableRef.value.toggleRowSelection(row, true);
        }
      });
    }
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('加载数据失败:', error);
  } finally {
    loading.value = false;
  }
}

// 搜索
function handleSearch() {
  currentPage.value = 1;
  loadData();
}

// 重置
function handleReset() {
  searchForm.value = {
    namespace: '',
    device_type: '',
    ip: '',
    mark: '',
    extra_message: '',
    available: undefined,
    note: '',
  };
  currentPage.value = 1;
  loadData();
}

// 分页
function handlePageChange(page: number) {
  currentPage.value = page;
  loadData();
}

function handleSizeChange(size: number) {
  pageSize.value = size;
  currentPage.value = 1;
  loadData();
}

// 编辑
function handleEdit(row: EnvMachine) {
  isEdit.value = true;
  editId.value = row.id;
  formData.value = {
    ip: row.ip || '',
    device_sn: row.device_sn || '',
    note: row.note || '',
    mark: row.mark || '',
    available: row.available,
    extra_message_raw: row.extra_message
      ? JSON.stringify(row.extra_message, null, 2)
      : '',
    device_type: row.device_type || '', // 保存设备类型
  };
  jsonError.value = '';
  dialogVisible.value = true;
}

// 删除
function handleDelete(row: EnvMachine) {
  const displayName = row.ip || row.id;
  ElMessageBox.confirm(`确定要删除设备 "${displayName}" 吗？`, '删除确认', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'warning',
  })
    .then(async () => {
      try {
        await deleteEnvMachineApi(row.id);
        ElMessage.success('删除成功');
        // 清除被删除设备的选中状态
        selectedIds.value.delete(row.id);
        selectedMachinesMap.value.delete(row.id);
        loadData();
      } catch (error) {
        // 错误提示由请求层全局拦截器统一弹出
        console.error('删除失败:', error);
      }
    })
    .catch(() => {
      // 用户取消或关闭确认框时静默，避免 Unhandled rejection
    });
}

// 选择变化
function handleSelectionChange(rows: EnvMachine[]) {
  selectedRows.value = rows;
  // 更新跨分页选中状态
  const currentPageIds = new Set(tableData.value.map((row) => row.id));
  // 移除当前页面未选中的
  currentPageIds.forEach((id) => {
    if (!rows.some((r) => r.id === id)) {
      selectedIds.value.delete(id);
      selectedMachinesMap.value.delete(id);
    }
  });
  // 添加当前页面选中的
  rows.forEach((row) => {
    selectedIds.value.add(row.id);
    selectedMachinesMap.value.set(row.id, row);
  });
}

// 批量删除
function handleBatchDelete() {
  const count = selectedIds.value.size;
  if (count === 0) {
    ElMessage.warning('请先选择要删除的设备');
    return;
  }

  ElMessageBox.confirm(`确定要删除选中的 ${count} 台设备吗？`, '批量删除确认', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'warning',
  })
    .then(async () => {
      try {
        const ids = [...selectedIds.value];
        const res = await batchDeleteEnvMachineApi(ids);
        if (res.success_count > 0) {
          ElMessage.success(`成功删除 ${res.success_count} 台设备`);
        }
        if (res.failed_count && res.failed_ids && res.failed_ids.length > 0) {
          ElMessage.warning(`${res.failed_count} 台设备删除失败`);
        }
        // 清空选中状态
        selectedIds.value.clear();
        selectedMachinesMap.value.clear();
        loadData();
      } catch (error) {
        // 错误提示由请求层全局拦截器统一弹出
        console.error('批量删除失败:', error);
      }
    })
    .catch(() => {
      // 用户取消或关闭确认框时静默，避免 Unhandled rejection
    });
}

// 批量启用（Linux 设备不支持启用，需过滤）
async function handleBatchEnable() {
  const machines = getSelectedMachines();
  // 过滤掉 Linux 设备（Linux 设备不支持启用功能）
  const filteredMachines = machines.filter((m) => m.device_type !== 'linux');

  if (filteredMachines.length === 0) {
    ElMessage.warning('没有可启用的设备（Linux 设备不支持启用功能）');
    return;
  }

  // 获取过滤后设备的 ID
  const filteredIds = filteredMachines.map((m) => m.id);

  // 预估跳过数量（检查是否缺少必要信息）
  let estimatedSkip = 0;
  filteredMachines.forEach((m) => {
    if (!m.mark || !m.extra_message) {
      estimatedSkip++;
    }
  });

  // 如果有 Linux 设备被过滤，提示用户
  const linuxCount = machines.length - filteredMachines.length;
  let confirmMsg = '';
  if (linuxCount > 0 && estimatedSkip > 0) {
    confirmMsg = `已排除 ${linuxCount} 台 Linux 设备（不支持启用）。确定启用剩余 ${filteredMachines.length} 台设备吗？（其中 ${estimatedSkip} 台可能因缺少必要信息而跳过）`;
  } else if (linuxCount > 0) {
    confirmMsg = `已排除 ${linuxCount} 台 Linux 设备（不支持启用）。确定启用剩余 ${filteredMachines.length} 台设备吗？`;
  } else if (estimatedSkip > 0) {
    confirmMsg = `确定要启用选中的 ${filteredMachines.length} 台设备吗？（其中 ${estimatedSkip} 台可能因缺少必要信息而跳过）`;
  } else {
    confirmMsg = `确定要启用选中的 ${filteredMachines.length} 台设备吗？`;
  }

  ElMessageBox.confirm(confirmMsg, '批量启用确认', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'info',
  })
    .then(async () => {
      try {
        const res = await batchEnableEnvMachineApi(filteredIds);
        if (res.success_count > 0) {
          ElMessage.success(`成功启用 ${res.success_count} 台设备`);
        }
        if (res.skipped_count > 0) {
          const details = res.skipped_items
            .map((item) => `${item.ip}: ${item.reason}`)
            .join('\n');
          ElMessageBox.alert(
            `${res.skipped_count} 台设备因不符合条件而跳过：\n\n${details}`,
            '部分设备跳过',
            {
              confirmButtonText: '确定',
              type: 'warning',
            },
          ).catch(() => {
            // 用户关闭提示框时静默，避免 Unhandled rejection
          });
        }
        loadData();
      } catch (error) {
        // 错误提示由请求层全局拦截器统一弹出
        console.error('批量启用失败:', error);
      }
    })
    .catch(() => {
      // 用户取消或关闭确认框时静默，避免 Unhandled rejection
    });
}

// 批量停用
async function handleBatchDisable() {
  const count = selectedIds.value.size;
  if (count === 0) {
    ElMessage.warning('请先选择要停用的设备');
    return;
  }

  ElMessageBox.confirm(`确定要停用选中的 ${count} 台设备吗？`, '批量停用确认', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'warning',
  })
    .then(async () => {
      try {
        const ids = [...selectedIds.value];
        const res = await batchDisableEnvMachineApi(ids);
        if (res.success_count > 0) {
          ElMessage.success(`成功停用 ${res.success_count} 台设备`);
        }
        if (res.failed_count > 0) {
          ElMessage.warning(`${res.failed_count} 台设备停用失败`);
        }
        loadData();
      } catch (error) {
        // 错误提示由请求层全局拦截器统一弹出
        console.error('批量停用失败:', error);
      }
    })
    .catch(() => {
      // 用户取消或关闭确认框时静默，避免 Unhandled rejection
    });
}

// 批量操作菜单命令处理
function handleBatchCommand(command: string) {
  switch (command) {
    case 'delete': {
      handleBatchDelete();
      break;
    }
    case 'disable': {
      handleBatchDisable();
      break;
    }
    case 'enable': {
      handleBatchEnable();
      break;
    }
    case 'import': {
      handleOpenImport();
      break;
    }
  }
}

// 行操作定义:内联最多 3 个,超过部分收进「更多」下拉;总数 <=3 时全部内联
interface RowOp {
  key: 'delete' | 'edit' | 'files' | 'logs' | 'remote';
  label: string;
}

// 行内「更多」菜单命令分发(下拉项与内联项共用)
function handleRowOp(key: string, row: EnvMachine) {
  switch (key) {
    case 'delete': {
      handleDelete(row);
      break;
    }
    case 'edit': {
      handleEdit(row);
      break;
    }
    case 'files': {
      handleFiles(row);
      break;
    }
    case 'logs': {
      handleViewLogs(row);
      break;
    }
    case 'remote': {
      handleDebug(row);
      break;
    }
  }
}

// 该行可见操作(按展示顺序:日志/远程/编辑优先内联,文件/删除靠后)
function getRowOps(row: EnvMachine): RowOp[] {
  const ops: Array<RowOp & { show: boolean }> = [
    {
      key: 'logs',
      label: '日志',
      // 日志只对 windows/mac 宿主机展示(worker 日志),离线不可看
      show:
        !row.is_virtual &&
        supportsWorkerLog(row.device_type as DeviceType) &&
        row.status !== 'offline',
    },
    {
      key: 'remote',
      label: '远程',
      show:
        !row.is_virtual &&
        (row.status === 'online' || row.status === 'using') &&
        row.device_type !== 'linux',
    },
    { key: 'edit', label: '编辑', show: true },
    {
      key: 'files',
      label: '文件',
      // 文件管理:windows/mac 宿主机且在线
      show:
        !row.is_virtual &&
        supportsWorkerLog(row.device_type as DeviceType) &&
        row.status === 'online',
    },
    { key: 'delete', label: '删除', show: true },
  ];
  return ops.filter((op) => op.show);
}

// 按行预计算内联与下拉分组,避免模板里重复计算
const rowOpsMap = computed(() => {
  const map = new Map<string, { inline: RowOp[]; more: RowOp[] }>();
  for (const row of tableData.value) {
    const all = getRowOps(row);
    map.set(row.id, {
      inline: all.length > 3 ? all.slice(0, 3) : all,
      more: all.length > 3 ? all.slice(3) : [],
    });
  }
  return map;
});

function opsOf(row: EnvMachine) {
  return (
    rowOpsMap.value.get(row.id) ?? {
      inline: [] as RowOp[],
      more: [] as RowOp[],
    }
  );
}

// 按行预计算扩展信息的分组：悬浮提示按组展示，多组标签配置时比整段 JSON 易读
const extraGroupsMap = computed(() => {
  const map = new Map<string, ExtraMessageGroup[]>();
  for (const row of tableData.value) {
    map.set(row.id, buildExtraMessageGroups(row.extra_message));
  }
  return map;
});

function extraGroupsOf(row: EnvMachine): ExtraMessageGroup[] {
  return extraGroupsMap.value.get(row.id) ?? [];
}

// 获取选中的设备列表
function getSelectedMachines(): EnvMachine[] {
  return [...selectedMachinesMap.value.values()];
}

// 打开导入弹窗
function handleOpenImport() {
  importFile.value = null;
  importResult.value = null;
  // 清空原生 input 元素的值，避免浏览器不触发 change 事件
  if (importFileInputRef.value) {
    importFileInputRef.value.value = '';
  }
  importDialogVisible.value = true;
}

// 文件选择变化
function handleFileChange(event: Event) {
  const target = event.target as HTMLInputElement;
  const file = target.files?.[0];
  if (file) {
    importFile.value = file;
    importResult.value = null;
  }
}

// 下载导入模板
async function handleDownloadTemplate() {
  try {
    const blob = await downloadImportTemplateApi();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = '虚拟设备导入模板.xlsx';
    a.click();
    window.URL.revokeObjectURL(url);
    ElMessage.success('模板下载成功');
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('模板下载失败:', error);
  }
}

// 执行导入
async function handleImport() {
  if (!importFile.value) {
    ElMessage.warning('请先选择要导入的文件');
    return;
  }

  importLoading.value = true;
  try {
    const res = await batchImportVirtualDevicesApi(importFile.value);
    importResult.value = res;
    if (res.success_count > 0) {
      ElMessage.success(`成功导入 ${res.success_count} 台设备`);
      loadData();
    }
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('导入失败:', error);
  } finally {
    importLoading.value = false;
  }
}

// 获取命名空间显示文本（使用 store getter）
function getNamespaceText(namespace: string) {
  return namespaceStore.getNamespaceText(namespace);
}

// 提交表单
async function handleSubmit() {
  // 验证扩展信息
  const extraMessage = validateJson();
  if (extraMessage === null) {
    ElMessage.warning('扩展信息 JSON 格式不正确，请修正后再保存');
    return;
  }

  // Linux 设备：放宽校验，不检查启用条件
  if (formData.value.device_type === 'linux') {
    dialogLoading.value = true;
    try {
      const updateData: EnvMachineUpdateParams = {
        ip: formData.value.ip,
        device_sn: formData.value.device_sn,
        mark: formData.value.mark,
        available: formData.value.available, // Linux 设备的 available 会被后端忽略
        note: formData.value.note,
        extra_message: extraMessage,
      };
      await updateEnvMachineApi(editId.value, updateData);
      ElMessage.success('更新成功');
      dialogVisible.value = false;
      loadData();
    } catch (error) {
      // 错误提示由请求层全局拦截器统一弹出
      console.error('保存失败:', error);
    } finally {
      dialogLoading.value = false;
    }
    return;
  }

  // Windows 设备：启用时检查标签和扩展信息
  if (formData.value.available) {
    const mark = formData.value.mark?.trim();

    // 检查标签是否填写
    if (!mark) {
      ElMessageBox.alert(
        '启用设备时必须填写标签。\n\n标签用于匹配扩展信息中的账号配置。',
        '无法启用',
        {
          confirmButtonText: '确定',
          type: 'warning',
        },
      );
      return;
    }

    // 检查扩展信息是否填写且包含每个标签对应的账号配置
    const missingTags = getMissingExtraMessageTags(
      formData.value.extra_message_raw,
      mark,
    );
    if (missingTags.length > 0) {
      ElMessageBox.alert(
        buildEnableBlockMessage(mark, missingTags),
        '无法启用',
        {
          confirmButtonText: '确定',
          type: 'warning',
        },
      );
      return;
    }
  }

  dialogLoading.value = true;
  try {
    const updateData: EnvMachineUpdateParams = {
      ip: formData.value.ip,
      device_sn: formData.value.device_sn,
      mark: formData.value.mark,
      available: formData.value.available,
      note: formData.value.note,
      extra_message: extraMessage,
    };
    await updateEnvMachineApi(editId.value, updateData);
    ElMessage.success('更新成功');
    dialogVisible.value = false;
    loadData();
  } catch (error) {
    // 错误提示由请求层全局拦截器统一弹出
    console.error('保存失败:', error);
  } finally {
    dialogLoading.value = false;
  }
}

// 初始加载
onMounted(async () => {
  // 加载命名空间配置
  await namespaceStore.loadNamespaceConfig();
  // 加载设备列表
  loadData();
});
</script>

<template>
  <Page auto-content-height>
    <div class="flex h-full flex-col">
      <!-- 搜索区域 -->
      <div class="env-search-area">
        <div class="env-search-form">
          <div class="env-search-item">
            <label class="env-search-label">命名空间</label>
            <ElSelect
              v-model="searchForm.namespace"
              placeholder="请选择"
              clearable
              style="width: 120px"
            >
              <ElOption
                v-for="opt in namespaceStore.namespaceOptions"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </ElSelect>
          </div>
          <div class="env-search-item">
            <label class="env-search-label">机器类型</label>
            <ElSelect
              v-model="searchForm.device_type"
              placeholder="请选择"
              clearable
              style="width: 150px"
            >
              <ElOption
                v-for="opt in DEVICE_TYPE_OPTIONS"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              >
                <DeviceTypeLabel :type="opt.value" />
              </ElOption>
            </ElSelect>
          </div>
          <div class="env-search-item">
            <label class="env-search-label">机器信息</label>
            <ElInput
              v-model="searchForm.ip"
              placeholder="搜索IP地址"
              clearable
              style="width: 180px"
            />
          </div>
          <div class="env-search-item">
            <label class="env-search-label">标签</label>
            <ElInput
              v-model="searchForm.mark"
              placeholder="搜索标签"
              clearable
              style="width: 150px"
            />
          </div>
          <div class="env-search-item">
            <label class="env-search-label">扩展信息</label>
            <ElInput
              v-model="searchForm.extra_message"
              placeholder="搜索手机号/用户名"
              clearable
              style="width: 180px"
            />
          </div>
          <div class="env-search-item">
            <label class="env-search-label">是否启用</label>
            <ElSelect
              v-model="searchForm.available"
              placeholder="全部"
              clearable
              style="width: 100px"
            >
              <ElOption label="是" :value="true" />
              <ElOption label="否" :value="false" />
            </ElSelect>
          </div>

          <div class="env-search-buttons">
            <ElButton type="primary" @click="handleSearch">查询</ElButton>
            <ElButton @click="handleReset">重置</ElButton>
            <ElDropdown trigger="click" @command="handleBatchCommand">
              <ElButton :icon="Grid" />
              <template #dropdown>
                <ElDropdownMenu>
                  <ElDropdownItem command="import">批量导入</ElDropdownItem>
                  <ElDropdownItem
                    command="delete"
                    :disabled="selectedIds.size === 0"
                  >
                    批量删除{{
                      selectedIds.size > 0 ? ` (${selectedIds.size})` : ''
                    }}
                  </ElDropdownItem>
                  <ElDropdownItem
                    command="enable"
                    :disabled="selectedIds.size === 0"
                  >
                    批量启用{{
                      selectedIds.size > 0 ? ` (${selectedIds.size})` : ''
                    }}
                  </ElDropdownItem>
                  <ElDropdownItem
                    command="disable"
                    :disabled="selectedIds.size === 0"
                  >
                    批量停用{{
                      selectedIds.size > 0 ? ` (${selectedIds.size})` : ''
                    }}
                  </ElDropdownItem>
                </ElDropdownMenu>
              </template>
            </ElDropdown>
          </div>
        </div>
      </div>

      <!-- 表格区域 -->
      <div class="env-table-wrapper">
        <ElTable
          ref="tableRef"
          :data="tableData"
          v-loading="loading"
          class="env-table"
          border
          row-key="id"
          @selection-change="handleSelectionChange"
        >
          <ElTableColumn type="selection" width="50" />
          <ElTableColumn prop="namespace" label="命名空间" min-width="100">
            <template #default="{ row }">
              {{ getNamespaceText(row.namespace) }}
            </template>
          </ElTableColumn>
          <!-- 列宽要放得下“图标 + 名称”：最宽的“鸿蒙移动”约 86px，加上单元格两侧共 44px 的内边距 -->
          <ElTableColumn prop="device_type" label="机器类型" min-width="140">
            <template #default="{ row }">
              <DeviceTypeLabel :type="row.device_type" />
            </template>
          </ElTableColumn>
          <ElTableColumn prop="ip" label="机器信息" min-width="120">
            <template #default="{ row }">
              <code v-if="row.ip" class="env-code">{{ row.ip }}</code>
              <span v-else class="env-dash">-</span>
            </template>
          </ElTableColumn>
          <ElTableColumn
            prop="device_sn"
            label="SN"
            min-width="100"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              {{ row.device_sn || '-' }}
            </template>
          </ElTableColumn>
          <ElTableColumn
            prop="device_version"
            label="版本号"
            min-width="130"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              {{ row.device_version || '-' }}
            </template>
          </ElTableColumn>
          <ElTableColumn
            prop="mark"
            label="标签"
            min-width="80"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              {{ row.mark || '-' }}
            </template>
          </ElTableColumn>
          <ElTableColumn
            prop="status"
            label="状态"
            min-width="70"
            align="center"
          >
            <template #default="{ row }">
              <!-- Linux 设备不显示状态，显示 - -->
              <span v-if="row.device_type === 'linux'" class="env-dash">-</span>
              <!-- 宿主机升级中：设备本身在线但执行通道经宿主 Worker 转发不可用 -->
              <span v-else-if="row.host_upgrading" class="env-status-upgrading">
                宿主升级中
              </span>
              <span v-else :class="getStatusClass(row.status)">{{
                getStatusText(row.status)
              }}</span>
            </template>
          </ElTableColumn>
          <ElTableColumn
            prop="available"
            label="是否启用"
            min-width="70"
            align="center"
          >
            <template #default="{ row }">
              <span
                :class="
                  row.available ? 'env-status-success' : 'env-status-danger'
                "
              >
                {{ row.available ? '是' : '否' }}
              </span>
            </template>
          </ElTableColumn>
          <ElTableColumn
            prop="note"
            label="备注"
            min-width="80"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              {{ row.note || '-' }}
            </template>
          </ElTableColumn>
          <ElTableColumn prop="extra_message" label="扩展信息" min-width="150">
            <template #default="{ row }">
              <!-- 单元格照旧单行省略；悬浮提示改为按组展示字段 -->
              <ElTooltip
                placement="top-start"
                effect="light"
                :show-after="200"
                :disabled="extraGroupsOf(row).length === 0"
                popper-class="env-extra-tip"
              >
                <template #content>
                  <div class="env-extra-groups">
                    <div
                      v-for="group in extraGroupsOf(row)"
                      :key="group.title ?? ''"
                      class="env-extra-group"
                    >
                      <div v-if="group.title" class="env-extra-group-title">
                        {{ group.title }}
                      </div>
                      <template v-for="field in group.fields" :key="field.key">
                        <span class="env-extra-key">{{ field.key }}</span>
                        <span class="env-extra-value">{{ field.value }}</span>
                      </template>
                    </div>
                  </div>
                </template>
                <span v-if="row.extra_message" class="env-extra-cell">
                  {{ formatExtraMessage(row.extra_message) }}
                </span>
                <span v-else class="env-dash">-</span>
              </ElTooltip>
            </template>
          </ElTableColumn>
          <ElTableColumn prop="version" label="版本" min-width="100">
            <template #default="{ row }">
              <span class="nowrap">{{ row.version || '-' }}</span>
            </template>
          </ElTableColumn>
          <ElTableColumn prop="operation" label="操作" min-width="150">
            <template #default="{ row }">
              <span class="nowrap">
                <a
                  v-for="op in opsOf(row).inline"
                  :key="op.key"
                  :class="
                    op.key === 'delete'
                      ? 'env-link env-link-danger'
                      : 'env-link'
                  "
                  @click="handleRowOp(op.key, row)"
                >
                  {{ op.label }}
                </a>
                <ElDropdown
                  v-if="opsOf(row).more.length > 0"
                  trigger="click"
                  popper-class="env-row-menu"
                  @command="(command: string) => handleRowOp(command, row)"
                >
                  <a class="env-more" title="更多操作">
                    <ElIcon :size="14"><ArrowDown /></ElIcon>
                  </a>
                  <template #dropdown>
                    <ElDropdownMenu>
                      <ElDropdownItem
                        v-for="op in opsOf(row).more"
                        :key="op.key"
                        :command="op.key"
                        :divided="
                          op.key === 'delete' && opsOf(row).more.length > 1
                        "
                        :class="
                          op.key === 'delete' ? 'env-dropdown-danger' : ''
                        "
                      >
                        {{ op.label }}
                      </ElDropdownItem>
                    </ElDropdownMenu>
                  </template>
                </ElDropdown>
              </span>
            </template>
          </ElTableColumn>
        </ElTable>

        <!-- 分页 -->
        <div class="env-pagination">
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
    </div>

    <!-- 编辑弹窗 -->
    <ElDialog
      v-model="dialogVisible"
      title="编辑设备"
      width="500px"
      :close-on-click-modal="false"
    >
      <ElForm label-width="80px">
        <ElFormItem label="IP地址">
          <ElInput v-model="formData.ip" placeholder="请输入IP地址" />
        </ElFormItem>

        <ElFormItem label="SN">
          <ElInput
            v-model="formData.device_sn"
            placeholder="请输入设备SN号（可选）"
          />
        </ElFormItem>

        <ElFormItem label="标签">
          <ElInput
            v-model="formData.mark"
            placeholder="请输入标签，多个用逗号分隔"
          />
        </ElFormItem>

        <!-- 是否启用（Linux 设备不支持启用功能，隐藏该选项） -->
        <ElFormItem v-if="formData.device_type !== 'linux'" label="是否启用">
          <ElSelect v-model="formData.available" style="width: 100%">
            <ElOption label="是" :value="true" />
            <ElOption label="否" :value="false" />
          </ElSelect>
        </ElFormItem>
        <!-- Linux 设备提示 -->
        <ElFormItem v-if="formData.device_type === 'linux'" label="是否启用">
          <span style="font-size: 12px; color: #999"
            >Linux 设备不支持启用功能（自动采集系统级性能数据）</span
          >
        </ElFormItem>

        <ElFormItem label="扩展信息">
          <CodeEditor
            v-model="formData.extra_message_raw"
            language="json"
            :height="300"
            placeholder="JSON格式，按标签存储账号信息"
            :line-wrapping="true"
            :line-numbers="false"
          />
          <div v-if="jsonError" class="json-error">{{ jsonError }}</div>
        </ElFormItem>

        <ElFormItem label="备注">
          <ElInput
            v-model="formData.note"
            type="textarea"
            :rows="1"
            placeholder="请输入备注信息"
          />
        </ElFormItem>
      </ElForm>

      <template #footer>
        <ElButton @click="dialogVisible = false">取消</ElButton>
        <ElButton type="primary" :loading="dialogLoading" @click="handleSubmit">
          确定
        </ElButton>
      </template>
    </ElDialog>

    <!-- 日志弹窗 -->
    <LogDialogV2
      v-model:visible="logDialogVisible"
      :machine-id="logMachineId"
      :machine-ip="logMachineIp"
      :machine-port="logMachinePort"
    />

    <!-- 批量导入弹窗 -->
    <ElDialog
      v-model="importDialogVisible"
      title="批量导入虚拟设备"
      width="500px"
      :close-on-click-modal="false"
    >
      <div class="import-dialog-content">
        <div class="import-step">
          <div class="import-step-title">第一步：下载导入模板</div>
          <ElButton type="primary" @click="handleDownloadTemplate">
            下载模板
          </ElButton>
        </div>

        <div class="import-step">
          <div class="import-step-title">第二步：选择要导入的文件</div>
          <input
            ref="importFileInputRef"
            type="file"
            accept=".xlsx"
            class="import-file-input"
            @change="handleFileChange"
          />
          <div v-if="importFile" class="import-file-name">
            已选择：{{ importFile.name }}
          </div>
        </div>

        <div v-if="importResult" class="import-result">
          <div class="import-result-title">导入结果</div>
          <div class="import-result-success">
            成功导入：{{ importResult.success_count }} 台
          </div>
          <div
            v-if="importResult.failed_items.length > 0"
            class="import-result-failed"
          >
            <div>失败项：</div>
            <ul>
              <li v-for="item in importResult.failed_items" :key="item.row">
                第 {{ item.row }} 行：{{ item.reason }}
              </li>
            </ul>
          </div>
        </div>
      </div>

      <template #footer>
        <ElButton @click="importDialogVisible = false">关闭</ElButton>
        <ElButton
          type="primary"
          :loading="importLoading"
          :disabled="!importFile"
          @click="handleImport"
        >
          导入
        </ElButton>
      </template>
    </ElDialog>
  </Page>
</template>

<style scoped>
.json-error {
  margin-top: 4px;
  font-size: 12px;
  color: #ff4d4f;
}

/* 搜索区域 */
.env-search-area {
  padding: 16px;
  margin-bottom: 16px;
  background: #fafafa;
  border-radius: 4px;
}

.env-search-form {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: flex-end;
}

.env-search-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.env-search-label {
  display: block;
  font-size: 12px;
  color: #666;
}

.env-search-buttons {
  display: flex;
  gap: 8px;
  align-items: flex-end;
}

/* 表格区域 */
.env-table-wrapper {
  flex: 1;
  padding: 16px;
  overflow: auto;
  background: #fff;
  border-radius: 4px;
}

.env-table-wrapper :deep(.el-table__body-wrapper) {
  overflow-x: auto;
}

.env-table {
  --el-table-border-color: #e8e8e8;
  --el-table-header-bg-color: #fafafa;
  --el-table-tr-bg-color: #fff;
  --el-table-row-hover-bg-color: #fafafa;
  --el-table-text-color: #333;
  --el-table-header-text-color: #333;
}

.env-table :deep(.el-table__inner-wrapper::before) {
  display: none;
}

.env-table :deep(.el-table__border-left-patch) {
  background-color: #e8e8e8 !important;
}

.env-table :deep(th.el-table__cell) {
  padding: 12px 10px !important;
  font-size: 13px;
  font-weight: 500;
  color: #333;
  white-space: nowrap;
  background: #fafafa !important;
  border-color: #e8e8e8 !important;
  border-right: 1px solid #e8e8e8 !important;
  border-bottom: 1px solid #e8e8e8 !important;
}

.env-table :deep(td.el-table__cell) {
  padding: 12px 10px !important;
  font-size: 13px;
  color: #333;
  border-color: #e8e8e8 !important;
  border-right: 1px solid #e8e8e8 !important;
  border-bottom: 1px solid #e8e8e8 !important;
}

.env-code {
  padding: 2px 6px;
  font-family: Consolas, Monaco, 'Courier New', monospace;
  font-size: 13px;
  background: #f5f5f5;
  border-radius: 4px;
}

.env-dash {
  color: #999;
}

.env-status-success {
  color: #52c41a;
}

.env-status-orange {
  color: #e6a23c;
}

.env-status-warning {
  color: #faad14;
}

.env-status-danger {
  color: #ff4d4f;
}

.env-status-upgrading {
  color: #1890ff;
}

.env-link {
  margin-right: 12px;
  color: #1890ff;
  text-decoration: none;
  cursor: pointer;
}

.env-link:hover {
  text-decoration: underline;
}

.env-link-danger {
  color: #ff4d4f;
}

.env-more {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  margin-left: 2px;
  vertical-align: middle;
  color: #666;
  cursor: pointer;
  border-radius: 4px;
}

.env-more:hover {
  color: #1890ff;
  background: #f0f0f0;
}

.env-pagination {
  display: flex;
  justify-content: flex-end;
  padding: 16px 0 0;
}

.nowrap {
  white-space: nowrap;
}

/* 扩展信息单元格：单行省略（提示改为自定义分组展示，不再用表格自带的溢出提示） */
.env-extra-cell {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 导入弹窗 */
.import-dialog-content {
  padding: 0 16px;
}

.import-step {
  margin-bottom: 24px;
}

.import-step-title {
  margin-bottom: 12px;
  font-size: 14px;
  font-weight: 500;
  color: #333;
}

.import-file-input {
  width: 100%;
  padding: 8px;
  font-size: 14px;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
}

.import-file-name {
  margin-top: 8px;
  font-size: 13px;
  color: #52c41a;
}

.import-result {
  padding: 16px;
  margin-top: 24px;
  background: #f5f5f5;
  border-radius: 4px;
}

.import-result-title {
  margin-bottom: 12px;
  font-size: 14px;
  font-weight: 500;
  color: #333;
}

.import-result-success {
  font-size: 13px;
  color: #52c41a;
}

.import-result-failed {
  margin-top: 12px;
  font-size: 13px;
  color: #ff4d4f;
}

.import-result-failed ul {
  padding-left: 20px;
  margin: 8px 0 0;
}

.import-result-failed li {
  margin-bottom: 4px;
}
</style>

<style>
/* 行操作下拉菜单(popper 挂 body),scoped 样式够不到,需全局样式 */
.el-popper.env-row-menu .env-dropdown-danger {
  color: #ff4d4f;
}

.el-popper.env-row-menu .env-dropdown-danger:hover {
  color: #ff4d4f;
  background: #fef0f0;
}

/* 扩展信息提示(popper 挂 body),scoped 样式够不到,需全局样式 */
.el-popper.env-extra-tip {
  max-width: 440px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 22px;
}

.el-popper.env-extra-tip .env-extra-groups {
  max-height: 50vh;
  overflow: auto;
}

/* 每组一个两列网格：左列字段名、右列字段值，同组内对齐 */
.el-popper.env-extra-tip .env-extra-group {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 2px 16px;
}

.el-popper.env-extra-tip .env-extra-group + .env-extra-group {
  padding-top: 8px;
  margin-top: 8px;
  border-top: 1px dashed #e8e8e8;
}

.el-popper.env-extra-tip .env-extra-group-title {
  grid-column: 1 / -1;
  margin-bottom: 2px;
  font-weight: 600;
  color: #1890ff;
}

.el-popper.env-extra-tip .env-extra-key {
  color: #8c8c8c;
}

.el-popper.env-extra-tip .env-extra-value {
  min-width: 0;
  color: #333;
  word-break: break-all;
  white-space: pre-wrap;
}
</style>
