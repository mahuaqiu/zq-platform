/**
 * env-machine 页面共享逻辑（index.vue / list.vue 共用，勿在单页内复制这些实现）
 *
 * 三条约定：
 * 1. 扩展信息（extra_message）按标签存储设备账号配置；标签支持英文逗号、中文逗号、
 *    顿号分隔（与 types.ts 的 validateMarkField 一致），启用校验要求每个标签都有对应配置。
 * 2. 多个标签使用同一份配置时，key 可以写成逗号分隔的多个标签（如 "windows_a,windows_b"），
 *    与后端 core/env_machine/extra_message.py 的解析、合并规则保持一致。
 * 3. API 请求失败由请求层全局拦截器统一弹一次错误提示（优先展示后端 detail），
 *    页面 catch 只做状态恢复与 console 记录，不再弹第二个提示。
 */
import {
  ALLOWED_TAG_PREFIXES,
  DEVICE_TYPE_OPTIONS,
  STATUS_OPTIONS,
} from '../types';

/**
 * 扩展信息示例文案（"标签名" 会被替换为实际标签），用于启用校验失败的提示弹窗
 */
export const EXTRA_MESSAGE_EXAMPLE = `{
  "标签名": {
    "username": "账号",
    "password": "密码"
  }
}`;

function isPlainObject(value: unknown): value is Record<string, any> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * 拆分标签：支持英文逗号、中文逗号、顿号分隔
 */
export function splitMarks(mark: null | string | undefined): string[] {
  return (mark || '')
    .split(/[,，、]/)
    .map((tag) => tag.trim())
    .filter(Boolean);
}

/**
 * 拆分扩展信息里的配置 key：单个标签或逗号分隔的多个标签
 */
export function splitTagKey(key: string): string[] {
  return splitMarks(key);
}

/**
 * 递归清理 JSON 中的 key/value 首尾空格
 */
export function trimJsonKeysAndValues(
  obj: Record<string, any>,
): Record<string, any> {
  const result: Record<string, any> = {};
  for (const key of Object.keys(obj)) {
    const trimmedKey = key.trim();
    const value = obj[key];
    if (typeof value === 'string') {
      result[trimmedKey] = value.trim();
    } else if (typeof value === 'object' && value !== null) {
      result[trimmedKey] = trimJsonKeysAndValues(value);
    } else {
      result[trimmedKey] = value;
    }
  }
  return result;
}

/**
 * 解析扩展信息 JSON 字符串，返回清理空格后的对象；
 * 空字符串返回空对象，格式非法返回 null
 */
export function parseExtraMessage(raw: string): null | Record<string, any> {
  const content = (raw || '').trim();
  if (!content) {
    return {};
  }
  try {
    return trimJsonKeysAndValues(JSON.parse(content));
  } catch {
    return null;
  }
}

/**
 * 扩展信息里的一条标签配置：key 是单个标签，或逗号分隔的多个标签（共用同一份配置）
 */
export interface TagConfigEntry {
  /** 扩展信息里的原始 key */
  key: string;
  /** key 拆出来的标签 */
  tags: string[];
  config: Record<string, any>;
}

/**
 * 拆出扩展信息里的全部标签配置；顶层值不是对象的字段（如 device_model）不是标签配置
 */
export function getTagConfigEntries(
  extra: null | Record<string, any> | undefined,
): TagConfigEntry[] {
  if (!isPlainObject(extra)) {
    return [];
  }
  const entries: TagConfigEntry[] = [];
  for (const [key, value] of Object.entries(extra)) {
    if (!isPlainObject(value)) {
      continue;
    }
    const tags = splitTagKey(key);
    if (tags.length > 0) {
      entries.push({ key, tags, config: value });
    }
  }
  return entries;
}

/**
 * 取标签对应的配置对象（按 key 顺序找第一个包含该标签的 key），没有则返回 null
 */
export function getTagConfig(
  extra: null | Record<string, any> | undefined,
  tag: string,
): null | Record<string, any> {
  return (
    getTagConfigEntries(extra).find((entry) => entry.tags.includes(tag))
      ?.config ?? null
  );
}

/**
 * 同一个标签出现在多个配置 key 里的情况（如 "a,b" 和 "b" 各一份）
 */
export interface TagConfigConflict {
  /** 出现在多个 key 里的标签 */
  tag: string;
  /** 包含该标签的全部 key，按出现顺序 */
  keys: string[];
}

/**
 * 找出同时出现在多个配置 key 里的标签。
 * 申请时按 key 顺序取第一个包含该标签的配置，这种写法会取到哪份取决于书写顺序，保存前要拦住。
 */
export function findTagConfigConflicts(
  extra: null | Record<string, any> | undefined,
): TagConfigConflict[] {
  const keysByTag = new Map<string, string[]>();
  for (const entry of getTagConfigEntries(extra)) {
    for (const tag of new Set(entry.tags)) {
      const keys = keysByTag.get(tag);
      if (keys) {
        keys.push(entry.key);
      } else {
        keysByTag.set(tag, [entry.key]);
      }
    }
  }
  return [...keysByTag]
    .filter(([, keys]) => keys.length > 1)
    .map(([tag, keys]) => ({ tag, keys }));
}

/**
 * 生成「标签出现在多个配置里」的提示文案；没有冲突时返回空串
 */
export function buildTagConflictMessage(
  conflicts: TagConfigConflict[],
): string {
  const first = conflicts[0];
  if (!first) return '';
  const others =
    conflicts.length > 1
      ? `（另有 ${conflicts.length - 1} 个标签同样重复）`
      : '';
  const where = first.keys.map((key) => `"${key}"`).join('、');
  return `标签 ${first.tag} 同时出现在 ${where} 里，同一标签只能保留一份配置${others}`;
}

/**
 * 校验扩展信息是否包含每个标签对应的账号配置，返回缺失的标签列表（空数组表示通过）。
 * JSON 非法时视为全部缺失（调用方一般已先做过格式校验）。
 */
export function getMissingExtraMessageTags(
  raw: string,
  mark: string,
): string[] {
  const tags = splitMarks(mark);
  if (tags.length === 0) {
    return [];
  }
  const parsed = parseExtraMessage(raw);
  if (parsed === null) {
    return tags;
  }
  return tags.filter((tag) => !isPlainObject(getTagConfig(parsed, tag)));
}

/**
 * 生成"无法启用"提示文案
 */
export function buildEnableBlockMessage(
  mark: string,
  missingTags: string[],
): string {
  const missingText =
    missingTags.length > 0 ? `，当前缺失：${missingTags.join('、')}` : '';
  const exampleKey = missingTags[0] || splitMarks(mark)[0] || '标签名';
  return [
    '需要填入扩展信息（机器使用的账号信息）才能启用设备。',
    '',
    `扩展信息需要包含标签 "${mark}" 对应的账号配置${missingText}。`,
    '',
    '示例格式：',
    EXTRA_MESSAGE_EXAMPLE.replace('标签名', exampleKey),
    '',
    '多个标签使用同一份配置时，key 可以写成 "标签1,标签2"。',
  ].join('\n');
}

/**
 * 配置的归一化签名：键的顺序不同、内容相同的配置视为同一份
 */
function configSignature(config: unknown): string {
  if (Array.isArray(config)) {
    return `[${config.map((item) => configSignature(item)).join(',')}]`;
  }
  if (isPlainObject(config)) {
    return `{${Object.keys(config)
      .filter((key) => config[key] !== undefined)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${configSignature(config[key])}`)
      .join(',')}}`;
  }
  return JSON.stringify(config) ?? 'null';
}

export interface ExtraMessageMergeResult {
  /** 合并后的扩展信息；无需合并或有冲突时为 null */
  merged: null | Record<string, any>;
  /** 被合并的组：合并前的 key → 合并后的 key */
  mergedGroups: Array<{ from: string[]; key: string }>;
  /** 同时出现在不同配置下的标签，需要人工处理 */
  conflicts: string[];
}

/**
 * 把配置完全相同的标签合并成一个逗号分隔的 key，减少重复内容
 * - 分组和组内标签都按首次出现的顺序排列，其余字段原位保留
 * - 同一标签出现在配置不同的多个 key 下时不合并（conflicts 记录这些标签）
 * - 结果与原内容相同时返回 merged=null（重复执行是幂等的）
 */
export function mergeExtraMessage(
  extra: null | Record<string, any> | undefined,
): ExtraMessageMergeResult {
  const result: ExtraMessageMergeResult = {
    merged: null,
    mergedGroups: [],
    conflicts: [],
  };
  if (!isPlainObject(extra)) {
    return result;
  }

  const entries = getTagConfigEntries(extra);
  const groups: Array<{
    config: Record<string, any>;
    sourceKeys: string[];
    tags: string[];
  }> = [];
  const groupBySignature = new Map<string, (typeof groups)[number]>();
  const signatureByKey = new Map<string, string>();
  const signatureByTag = new Map<string, string>();
  for (const entry of entries) {
    const signature = configSignature(entry.config);
    let group = groupBySignature.get(signature);
    if (!group) {
      group = { config: entry.config, sourceKeys: [], tags: [] };
      groupBySignature.set(signature, group);
      groups.push(group);
    }
    group.sourceKeys.push(entry.key);
    signatureByKey.set(entry.key, signature);
    // 组内标签按首次出现的顺序排列（不用展开合并去重：lint 自动修复可能对调展开顺序）
    for (const tag of entry.tags) {
      if (!group.tags.includes(tag)) {
        group.tags.push(tag);
      }
    }
    for (const tag of entry.tags) {
      const owner = signatureByTag.get(tag) ?? signature;
      if (owner !== signature && !result.conflicts.includes(tag)) {
        result.conflicts.push(tag);
      }
      signatureByTag.set(tag, owner);
    }
  }
  result.mergedGroups = groups
    .filter((group) => group.sourceKeys.length > 1)
    .map((group) => ({
      from: [...group.sourceKeys],
      key: group.tags.join(','),
    }));
  if (result.conflicts.length > 0) {
    return result;
  }

  const merged: Record<string, any> = {};
  const emitted = new Set<string>();
  for (const [key, value] of Object.entries(extra)) {
    const group = groupBySignature.get(signatureByKey.get(key) ?? '');
    if (!group) {
      merged[key] = value;
      continue;
    }
    const mergedKey = group.tags.join(',');
    if (emitted.has(mergedKey)) {
      continue; // 同组的后续 key 并入首次出现的 key
    }
    merged[mergedKey] = value;
    emitted.add(mergedKey);
  }
  result.merged =
    configSignature(merged) === configSignature(extra) ? null : merged;
  return result;
}

/**
 * 获取状态文本
 */
export function getStatusText(status: string): string {
  const opt = STATUS_OPTIONS.find((o) => o.value === status);
  return opt?.label || status;
}

/**
 * 获取状态样式类（类名定义在各页面的 scoped style 中）
 */
export function getStatusClass(status: string): string {
  const statusMap: Record<string, string> = {
    online: 'env-status-success',
    using: 'env-status-orange',
    offline: 'env-status-warning',
    upgrading: 'env-status-upgrading',
  };
  return statusMap[status] || '';
}

/**
 * 格式化扩展信息（表格列展示用）
 */
export function formatExtraMessage(extra: Record<string, any>): string {
  const parts: string[] = [];
  if (extra.CPU) parts.push(`CPU: ${extra.CPU}`);
  if (extra.RAM) parts.push(`RAM: ${extra.RAM}`);
  if (extra.device_model) parts.push(extra.device_model);
  return parts.join(', ') || JSON.stringify(extra);
}

/**
 * 扩展信息提示里的一行字段
 */
export interface ExtraMessageField {
  key: string;
  /** 展示值：空值显示为 -，对象/数组压成一行 JSON */
  value: string;
}

/**
 * 扩展信息提示里的一个分组：标签下的对象配置各自成组；顶层的普通字段归入无标题组
 */
export interface ExtraMessageGroup {
  /** 分组标题（扩展信息里的原始 key）；无标题组为 null */
  title: null | string;
  /** 分组包含的标签；多个标签共用一份配置时有多个，无标题组为空 */
  tags: string[];
  fields: ExtraMessageField[];
}

function formatExtraFieldValue(value: unknown): string {
  if (value === null || value === undefined || value === '') {
    return '-';
  }
  return isPlainObject(value) || Array.isArray(value)
    ? JSON.stringify(value)
    : String(value);
}

/**
 * 把扩展信息拆成分组，供表格提示逐组展示（多组标签配置时比整段 JSON 易读）
 * 顶层字段按原顺序处理：对象类型的各自成组，其余集中放在开头的无标题组里
 */
export function buildExtraMessageGroups(
  extra: null | Record<string, any> | undefined,
): ExtraMessageGroup[] {
  if (!isPlainObject(extra)) {
    return [];
  }
  const looseFields: ExtraMessageField[] = [];
  const groups: ExtraMessageGroup[] = [];
  for (const [key, value] of Object.entries(extra)) {
    if (isPlainObject(value)) {
      groups.push({
        title: key,
        tags: splitTagKey(key),
        fields: Object.entries(value).map(([fieldKey, fieldValue]) => ({
          key: fieldKey,
          value: formatExtraFieldValue(fieldValue),
        })),
      });
    } else {
      looseFields.push({ key, value: formatExtraFieldValue(value) });
    }
  }
  return looseFields.length > 0
    ? [{ title: null, tags: [], fields: looseFields }, ...groups]
    : groups;
}

/**
 * 标签卡片配色
 */
export interface TagColor {
  /** 卡片背景色 */
  bg: string;
  /** 文字颜色 */
  fg: string;
  /** 边框色 */
  border: string;
}

/**
 * 标签前缀 → 卡片配色。同一平台类型的标签颜色一致，一眼能按类型区分
 */
const TAG_PREFIX_COLORS: Record<string, TagColor> = {
  windows: { bg: '#e6f4ff', fg: '#0958d9', border: '#91caff' },
  web: { bg: '#e6fffb', fg: '#0a7a7a', border: '#b5f5ec' },
  android: { bg: '#f6ffed', fg: '#237804', border: '#b7eb8f' },
  ios: { bg: '#f9f0ff', fg: '#642ab9', border: '#d3adf7' },
  mac: { bg: '#f9f0ff', fg: '#642ab9', border: '#d3adf7' },
  harmony_mobile: { bg: '#fff7e6', fg: '#8f5500', border: '#ffd591' },
  harmony_pc: { bg: '#fff7e6', fg: '#8f5500', border: '#ffd591' },
  api: { bg: '#fff0f6', fg: '#c41d7f', border: '#ffadd2' },
};

const TAG_FALLBACK_COLOR: TagColor = {
  bg: '#f5f5f5',
  fg: '#595959',
  border: '#d9d9d9',
};

/**
 * 取标签的卡片配色：按标签前缀（匹配规则同 types.ts 的 validateSingleTag）
 */
export function getTagColor(tag: string): TagColor {
  const prefix = ALLOWED_TAG_PREFIXES.find(
    (item) => tag === item || tag.startsWith(`${item}_`),
  );
  return (prefix && TAG_PREFIX_COLORS[prefix]) || TAG_FALLBACK_COLOR;
}

/**
 * 获取设备类型文本
 */
export function getDeviceTypeText(type: string): string {
  const opt = DEVICE_TYPE_OPTIONS.find((o) => o.value === type);
  return opt?.label || type;
}
