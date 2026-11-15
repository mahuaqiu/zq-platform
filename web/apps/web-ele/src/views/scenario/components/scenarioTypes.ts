// apps/web-ele/src/views/scenario/components/scenarioTypes.ts
// 场景步骤类型的单一来源：显示名 / 归类分组 / 验证子类型 / 归类转换。
// edit.vue、StepDrawer.vue、TypeGroupMenu.vue、InsertAwModal.vue 共用，避免多份映射漂移。
import type { ScenarioStep } from '#/api/core/scenario';

/** 类型显示名（action_type → 中文名） */
export const TYPE_NAMES: Record<string, string> = {
  ocr_click: '点击OCR文字',
  image_click: '点击图片',
  click: '点击坐标',
  ocr_input: 'OCR输入',
  input: '直接输入',
  paste: '粘贴',
  swipe: '滑动',
  scroll: '滚动',
  press: '按键',
  ocr_wait: '等待文字出现',
  ocr_assert: '断言文字',
  image_assert: '断言图片',
  ocr_exist: '文字存在检查',
  start_app: '拉起APP',
  stop_app: '停止APP',
  cmd_exec: '命令行',
  navigate: '打开网页',
  wait: '等待',
  verify: '验证点',
  screenshot: '手动截图',
  manual: '手动截图',
  note: '备注',
};

/** 验证子类型（verify 步骤 action_params.sub 的可取值） */
export const VERIFY_SUBS = [
  'ocr_wait',
  'ocr_assert',
  'image_assert',
  'ocr_exist',
] as const;
export type VerifySub = (typeof VERIFY_SUBS)[number];

/** 验证子类型显示名 */
export const SUB_NAMES: Record<string, string> = {
  ocr_wait: '等待出现',
  ocr_assert: '断言存在',
  image_assert: '断言图片存在',
  ocr_exist: '存在检查',
};

export interface TypeGroup {
  key: string;
  label: string;
  types: string[];
}

/** 归类分组（卡片类型标签菜单与抽屉类型下拉共用同一份映射） */
export const TYPE_GROUPS: TypeGroup[] = [
  { key: 'click', label: '点击', types: ['ocr_click', 'image_click', 'click'] },
  { key: 'input', label: '输入', types: ['ocr_input', 'input', 'paste'] },
  { key: 'gesture', label: '手势 / 按键', types: ['swipe', 'scroll', 'press'] },
  { key: 'verify', label: '验证（回放时作为断言）', types: [...VERIFY_SUBS] },
  {
    key: 'system',
    label: '应用 / 系统',
    types: ['start_app', 'stop_app', 'cmd_exec', 'navigate', 'wait'],
  },
];

const GROUP_INDEX = new Map<string, TypeGroup>();
TYPE_GROUPS.forEach((g) => g.types.forEach((t) => GROUP_INDEX.set(t, g)));

/** 类型是否可归类（screenshot/manual 等证据节点不在任何分组，不出归类菜单） */
export function classifiable(type: string): boolean {
  return GROUP_INDEX.has(type);
}

/** 类型所在分组；不在任何分组时返回 undefined */
export function groupOf(type: string): TypeGroup | undefined {
  return GROUP_INDEX.get(type);
}

/** verify 步骤的有效类型是其 sub（用于分组禁选判断与下拉回显） */
export function effectiveType(
  step: Pick<ScenarioStep, 'action_params' | 'action_type'>,
): string {
  return step.action_type === 'verify'
    ? String(step.action_params?.sub || 'ocr_assert')
    : step.action_type;
}

export function typeLabel(type: string): string {
  return TYPE_NAMES[type] || type;
}

export function isVerifyType(type: string): boolean {
  return (VERIFY_SUBS as readonly string[]).includes(type);
}

/**
 * 归类 / 改类型的统一转换：
 * - 选非验证类型：只改 action_type，action_params 原样保留，source 不变；
 * - 选验证类型：转为 verify 步骤结构（source='verify'，params={sub, target 继承, timeout:5}）；
 * - 选 note：清空遗留参数（note 只携带 text，避免其它类型 target/value 残留进导出）。
 */
export function buildTypeChange(
  step: Pick<ScenarioStep, 'action_params' | 'source'>,
  picked: string,
): { action_params: Record<string, any>; action_type: string; source: string } {
  if (isVerifyType(picked)) {
    return {
      action_type: 'verify',
      source: 'verify',
      action_params: {
        sub: picked,
        target: step.action_params?.target || '',
        timeout: 5,
      },
    };
  }
  return {
    action_type: picked,
    source: step.source,
    action_params: picked === 'note' ? {} : (step.action_params || {}),
  };
}
