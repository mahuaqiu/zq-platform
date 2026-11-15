// apps/web-ele/src/api/core/actionAtom.ts
// 原子方法（AW）清单：分组列表 / YAML 导入(唯一批量写入口) / 轻量管理。
export interface AtomParam {
  key: string;
  label: string;
  type: 'bool' | 'enum' | 'int' | 'number' | 'string';
  options?: null | string[];
  required?: boolean;
}

export interface AtomAction {
  code: string;
  name: string;
  verify: boolean;
  description?: null | string;
  params_schema: AtomParam[];
  enabled: boolean;
  source: string;
  sort: number;
}

export interface AtomGroup {
  key: string;
  label: string;
  actions: AtomAction[];
}

import { requestClient } from '#/api/request';

export function getActionAtomApi() {
  return requestClient.get<{ groups: AtomGroup[] }>(
    '/api/core/scenario/action-atom',
  );
}

export function importActionAtomApi(yamlText: string) {
  return requestClient.post<{
    added: number;
    groups: number;
    updated: number;
  }>('/api/core/scenario/action-atom/import', { yaml_text: yamlText });
}

export function updateActionAtomApi(
  code: string,
  data: { description?: string; enabled?: boolean; name?: string },
) {
  return requestClient.put(`/api/core/scenario/action-atom/${code}`, data);
}

export function moveActionAtomApi(code: string, dir: -1 | 1) {
  return requestClient.post(`/api/core/scenario/action-atom/${code}/move`, {
    dir,
  });
}

export function deleteActionAtomApi(code: string) {
  return requestClient.delete(`/api/core/scenario/action-atom/${code}`);
}
