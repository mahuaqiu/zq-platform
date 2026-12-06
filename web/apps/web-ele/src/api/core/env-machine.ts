import { useAppConfig } from '@vben/hooks';

import { baseRequestClient, requestClient } from '#/api/request';

/**
 * 执行机类型定义
 */
export interface EnvMachine {
  id: string;
  namespace: string;
  ip: string;
  port: string;
  mark?: string;
  device_type: string;
  device_sn?: string;
  asset_number?: string;
  available: boolean;
  status: string;
  status_display?: string;
  /** 同 IP 宿主机（windows/mac）升级中（仅移动/鸿蒙设备可能为 true） */
  host_upgrading?: boolean;
  note?: string;
  extra_message?: Record<string, any>;
  /** Worker 软件版本 */
  version?: string;
  /** 设备系统版本（Worker 启动时查询一次后上报） */
  device_version?: string;
  sync_time?: string;
  last_keepusing_time?: string;
  sort: number;
  is_deleted: boolean;
  sys_create_datetime?: string;
  sys_update_datetime?: string;
  is_virtual: boolean; // 是否为虚拟设备
}

/**
 * 查询参数
 */
export interface EnvMachineQueryParams {
  namespace?: string; // 改为可选，空表示查询全部
  device_type?: string;
  ip?: string;
  asset_number?: string;
  mark?: string;
  available?: boolean;
  status?: string;
  note?: string;
  extra_message?: string;
  page: number;
  page_size: number;
}

/**
 * 创建参数
 */
export interface EnvMachineCreateParams {
  namespace: string;
  device_type: string;
  asset_number: string;
  ip?: string;
  device_sn?: string;
  note?: string;
  is_virtual?: boolean; // 是否为虚拟设备（页面新增时默认为虚拟设备）
}

/**
 * 更新参数
 */
export interface EnvMachineUpdateParams {
  asset_number?: string;
  ip?: string;
  device_sn?: string;
  mark?: string;
  available?: boolean;
  note?: string;
  extra_message?: Record<string, any>;
}

/**
 * 分页响应
 */
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
}

/**
 * 获取命名空间配置
 * 返回格式: {"meeting_gamma": "集成验证", "meeting_app": "APP", ...}
 */
export async function getNamespaceConfigApi() {
  return requestClient.get<Record<string, string>>('/api/core/env/namespaces');
}

/**
 * 获取执行机列表
 */
export async function getEnvMachineListApi(params: EnvMachineQueryParams) {
  return requestClient.get<PaginatedResponse<EnvMachine>>('/api/core/env', {
    params,
  });
}

/**
 * 新增执行机
 */
export async function createEnvMachineApi(data: EnvMachineCreateParams) {
  return requestClient.post<EnvMachine>('/api/core/env', data);
}

/**
 * 更新执行机
 */
export async function updateEnvMachineApi(
  id: string,
  data: EnvMachineUpdateParams,
) {
  return requestClient.put<EnvMachine>(`/api/core/env/${id}`, data);
}

/**
 * 删除执行机
 */
export async function deleteEnvMachineApi(id: string) {
  return requestClient.delete(`/api/core/env/${id}`);
}

/**
 * 日志查询参数（三选一，互斥）
 */
export interface MachineLogQueryParams {
  /** lines 模式：返回最后 N 行（范围 1-2000，默认 400） */
  lines?: number;
  /** request_id 模式：grep 搜索指定 request_id 的日志 */
  request_id?: string;
  /** time_range 模式：开始时间 ISO 8601 格式 */
  start_time?: string;
  /** time_range 模式：结束时间 ISO 8601 格式（需与 start_time 同时提供） */
  end_time?: string;
}

/**
 * 日志响应
 */
export interface MachineLogResponse {
  content: string;
  /** 返回的日志行数（从响应头 X-Log-Count 获取） */
  log_count: number;
  /** 扫描的日志文件数（从响应头 X-Files-Scanned 获取） */
  files_scanned: number;
}

/**
 * 获取设备日志
 * 支持三种查询模式（互斥）：
 * - lines: 返回最后 N 行
 * - request_id: grep 搜索指定 request_id
 * - time_range: 按时间区间过滤（最多 5 分钟）
 */
export async function getMachineLogsApi(
  machineId: string,
  params?: MachineLogQueryParams | number,
  options?: { signal?: AbortSignal },
) {
  // 支持旧调用方式：直接传 lines 数值
  const queryParams: MachineLogQueryParams =
    typeof params === 'number' ? { lines: params } : (params ?? { lines: 400 });

  return requestClient.get<MachineLogResponse>(
    `/api/core/env/machine/${machineId}/logs`,
    { params: queryParams, timeout: 40_000, ...options },
  );
}

/**
 * 调试操作参数
 */
export interface DebugActionParams {
  action_type:
    | 'click'
    | 'double_click'
    | 'input'
    | 'paste'
    | 'press'
    | 'release_session'
    | 'right_click'
    | 'screenshot'
    | 'swipe'
    | 'unlock_screen';
  params: Record<string, any>;
}

/**
 * 调试操作结果
 */
export interface DebugActionResult {
  success: boolean;
  result?: {
    error?: string;
    screenshot_base64?: string;
  };
}

/**
 * 设备调试操作
 */
export async function debugDeviceActionApi(
  deviceId: string,
  params: DebugActionParams,
  timeout?: number,
) {
  return requestClient.post<DebugActionResult>(
    `/api/core/env/${deviceId}/debug-action`,
    params,
    timeout ? { timeout } : undefined,
  );
}

/**
 * 获取单个设备详情
 */
export async function getEnvMachineDetailApi(id: string) {
  return requestClient.get<EnvMachine>(`/api/core/env/${id}`);
}

/**
 * 批量删除响应
 */
export interface BatchDeleteResponse {
  success_count: number;
  failed_count?: number;
  failed_ids: string[];
}

/**
 * 批量删除执行机
 */
export async function batchDeleteEnvMachineApi(ids: string[]) {
  return requestClient.post<BatchDeleteResponse>('/api/core/env/batch-delete', {
    ids,
  });
}

/**
 * 批量导入响应
 */
export interface BatchImportResponse {
  success_count: number;
  failed_items: Array<{
    reason: string;
    row: number;
  }>;
}

/**
 * 批量导入虚拟设备
 */
export async function batchImportVirtualDevicesApi(file: File) {
  const formData = new FormData();
  formData.append('file', file);
  return requestClient.post<BatchImportResponse>(
    '/api/core/env/batch-import-virtual',
    formData,
    {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    },
  );
}

/**
 * 下载虚拟设备导入模板
 */
export async function downloadImportTemplateApi() {
  return requestClient.get<Blob>('/api/core/env/import-template', {
    responseType: 'blob',
  });
}

/**
 * 批量执行命令请求
 */
export interface BatchCommandRequest {
  ids: string[];
  command: string;
}

/**
 * 单台设备执行结果
 */
export interface CommandResultItem {
  id: string;
  ip: string;
  device_type: string;
  device_name: string;
  success: boolean;
  stdout: string;
  stderr: string;
  duration_seconds: number;
}

/**
 * 批量执行命令响应
 */
export interface BatchCommandResponse {
  results: CommandResultItem[];
  total: number;
  success_count: number;
  failed_count: number;
}

/**
 * 批量执行命令
 */
export async function batchExecuteCommandApi(data: BatchCommandRequest) {
  return requestClient.post<BatchCommandResponse>(
    '/api/core/env/batch-execute-command',
    data,
    { timeout: 600_000 }, // 整体超时 10 分钟（支持大批量执行）
  );
}

/**
 * 批量启用时跳过的设备
 */
export interface SkippedItem {
  id: string;
  ip: string;
  reason: string;
}

/**
 * 批量停用时失败的设备
 */
export interface FailedItem {
  id: string;
  ip: string;
}

/**
 * 批量启用响应
 */
export interface BatchEnableResponse {
  success_count: number;
  skipped_count: number;
  skipped_items: SkippedItem[];
}

/**
 * 批量停用响应
 */
export interface BatchDisableResponse {
  success_count: number;
  failed_count: number;
  failed_items: FailedItem[];
}

/**
 * 批量启用设备
 */
export async function batchEnableEnvMachineApi(ids: string[]) {
  return requestClient.post<BatchEnableResponse>('/api/core/env/batch-enable', {
    ids,
  });
}

/**
 * 批量停用设备
 */
export async function batchDisableEnvMachineApi(ids: string[]) {
  return requestClient.post<BatchDisableResponse>(
    '/api/core/env/batch-disable',
    { ids },
  );
}

/**
 * ===== 执行机产物文件管理 =====
 */

export interface WorkerFileEntry {
  name: string;
  is_dir: boolean;
  size: number;
  /** epoch 秒 */
  mtime: number;
}

export interface WorkerFileList {
  path: string;
  /** worker 端产物根目录绝对路径(老版本 worker 无该字段) */
  root?: string;
  entries: WorkerFileEntry[];
  /** 目录条目超过 worker 端上限(2000)时为 true,列表被截断 */
  truncated?: boolean;
}

/** 列出 worker 产物目录内容(path 相对根目录,缺省为根) */
export function listWorkerFilesApi(machineId: string, path?: string) {
  return requestClient.get<WorkerFileList>(
    `/api/core/env/machine/${machineId}/files`,
    {
      params: path ? { path } : {},
    },
  );
}

/**
 * 浏览器原生下载 URL(?token= 走后端 QUERY_TOKEN_ALLOWED_PATTERNS 白名单)
 * window.open 打开后由浏览器下载条接管,页内不显示进度
 */
export function getWorkerFileDownloadUrl(
  machineId: string,
  path: string,
  token: string,
  options?: { zip?: boolean },
): string {
  const { apiURL } = useAppConfig(import.meta.env, import.meta.env.PROD);
  const params = new URLSearchParams({ path, token });
  if (options?.zip) params.set('zip', 'true');
  return `${apiURL}/api/core/env/machine/${machineId}/files/download?${params.toString()}`;
}

/** 上传进度事件(axios 原生对象不含额外依赖,这里用最小形状) */
export interface UploadProgressEvent {
  loaded: number;
  total?: number;
}

/** 直连上传结果(worker 返回 {name,size,rel_path}) */
export interface WorkerFileUploadResult {
  name: string;
  size: number;
  rel_path: string;
}

/**
 * 上传文件直连 worker(不经平台转发):worker 端限速(默认 5MB/s)的慢读
 * 背压会真实拖住浏览器发送,onUploadProgress 即真实进度。浏览器跨域由
 * worker 端 CORS 放行;worker 不可达/预检失败时抛错(code ERR_NETWORK 等),
 * 由调用方提示。上限 1GiB 与 worker files.max_upload_size_mb 统一。
 * 用 baseRequestClient 的裸 axios 实例(无拦截器/无 baseURL 改写,绝对
 * URL 直指 worker;绝对 URL 下 axios 忽略 baseURL)。
 */
export function uploadWorkerFileDirectApi(
  ip: string,
  port: number | string,
  options: {
    file: File;
    name: string;
    onUploadProgress?: (event: UploadProgressEvent) => void;
    overwrite?: boolean;
    path?: string;
    signal?: AbortSignal;
  },
) {
  const params: Record<string, string> = {
    name: options.name,
    overwrite: String(options.overwrite ?? false),
  };
  if (options.path) params.path = options.path;
  return baseRequestClient.instance.post<WorkerFileUploadResult>(
    `http://${ip}:${port}/files/upload`,
    options.file,
    {
      headers: { 'Content-Type': 'application/octet-stream' },
      onUploadProgress: options.onUploadProgress,
      params,
      // 1GiB / 5MB/s 约 3.5 分钟,不设超时
      timeout: 0,
      signal: options.signal,
    },
  );
}

/** 删除 worker 产物文件或空目录 */
export function deleteWorkerFileApi(machineId: string, path: string) {
  return requestClient.delete(`/api/core/env/machine/${machineId}/files`, {
    params: { path },
  });
}
