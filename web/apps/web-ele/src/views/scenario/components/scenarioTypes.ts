// apps/web-ele/src/views/scenario/components/scenarioTypes.ts
// 场景步骤类型的单一来源：显示名 / 归类分组 / 验证子类型 / 归类转换。
// 显示名与验证标记优先读原子方法库（YAML 导入联动），未命中回退内置映射。
// edit.vue、StepDrawer.vue、InsertAwModal.vue 共用，避免多份映射漂移。
import type { ScenarioStep } from '#/api/core/scenario';

import { useAtomActions } from '../composables/useAtomActions';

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

export interface TypeGroup {
  key: string;
  label: string;
  types: string[];
}

/** verify 步骤的有效类型是其 sub（用于回显） */
export function effectiveType(
  step: Pick<ScenarioStep, 'action_params' | 'action_type'>,
): string {
  return step.action_type === 'verify'
    ? String(step.action_params?.sub || 'ocr_assert')
    : step.action_type;
}

export function typeLabel(type: string): string {
  // 原子方法库（YAML 导入）优先，未命中回退内置映射 / code 原文
  return useAtomActions().nameOf(type);
}

export function isVerifyType(type: string): boolean {
  return useAtomActions().isVerify(type);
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
