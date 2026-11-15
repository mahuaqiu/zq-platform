// apps/web-ele/src/api/core/scenario.ts
import { requestClient } from '#/api/request';

export interface ScenarioUserConfig {
  user: string;
  tag: string;
}

export interface ScenarioStep {
  id: string;
  seq: number;
  user: string;
  source: string;
  action_type: string;
  action_params: Record<string, any>;
  screenshot_url?: null | string;
  extra_shots?: { url?: null | string; user: string }[];
  enabled: boolean;
  note?: null | string;
}

export interface Scenario {
  id: string;
  name: string;
  description?: null | string;
  namespace: string;
  users_config: ScenarioUserConfig[];
  status: 'draft' | 'saved';
  machines?: null | Record<string, any>;
  steps?: ScenarioStep[];
  /** 列表行附加字段 */
  creator_name?: null | string;
  sys_create_datetime?: null | string;
  sys_update_datetime?: null | string;
}

export interface StepIn {
  /** 已有步骤ID：编辑器保存传入以保留截图（后端按 id 就地更新），未命中/不传视为新增 */
  id?: null | string;
  /** 编辑器保存时回传展示序号；后端按传入顺序重排，此字段仅为前端往返兼容 */
  seq?: number;
  user: string;
  source?: string;
  action_type: string;
  action_params: Record<string, any>;
  screenshot_b64?: null | string;
  extra_shots_b64?: { b64: string; user: string }[];
  enabled?: boolean;
  note?: null | string;
}

export function createScenarioApi(data: {
  description?: string;
  name: string;
  namespace: string;
  users_config: ScenarioUserConfig[];
}) {
  return requestClient.post<Scenario>('/api/core/scenario', data);
}

export function getScenarioListApi(params: {
  creator?: string;
  keyword?: string;
  page: number;
  page_size: number;
  tag?: string;
}) {
  return requestClient.get<{ items: Scenario[]; total: number }>(
    '/api/core/scenario',
    { params },
  );
}

export function getScenarioDetailApi(id: string) {
  return requestClient.get<Scenario>(`/api/core/scenario/${id}`);
}

export function saveScenarioApi(id: string, data: ScenarioSaveData) {
  return requestClient.put<Scenario>(`/api/core/scenario/${id}`, data);
}

export interface ScenarioSaveData {
  description?: string;
  name?: string;
  steps?: StepIn[];
}

export function deleteScenarioApi(id: string) {
  return requestClient.delete(`/api/core/scenario/${id}`);
}

export function startRecordApi(id: string) {
  return requestClient.post<{
    machines: Record<string, any>;
    recording_session_id: string;
  }>(`/api/core/scenario/${id}/record/start`);
}

export function stopRecordApi(id: string, release = true) {
  return requestClient.post(`/api/core/scenario/${id}/record/stop`, { release });
}

export function keepaliveApi(id: string) {
  return requestClient.post<{ expired: boolean; remaining_seconds: number }>(
    `/api/core/scenario/${id}/keepalive`,
  );
}

export function insertSnapshotApi(id: string) {
  return requestClient.post<{ errors?: Record<string, string>; seq: number }>(
    `/api/core/scenario/${id}/insert-snapshot`,
  );
}

export function getTagOptionsApi(namespace: string) {
  return requestClient.get<string[]>(`/api/core/scenario/tag-options`, {
    params: { namespace },
  });
}

export function exportScenarioUrl(id: string) {
  return `/api/core/scenario/${id}/export`;
}
