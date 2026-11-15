// apps/web-ele/src/views/scenario/composables/useAtomActions.ts
// 原子方法清单的组合式缓存：编辑页/插入弹窗/管理页共用一次加载。
import { computed, reactive } from 'vue';

import type { AtomAction, AtomGroup } from '#/api/core/actionAtom';

import {
  deleteActionAtomApi,
  getActionAtomApi,
  importActionAtomApi,
  moveActionAtomApi,
  updateActionAtomApi,
} from '#/api/core/actionAtom';

/** 内置兜底（种子导入前的显示名，与历史 scenarioTypes 映射一致） */
export const BUILTIN_TYPE_NAMES: Record<string, string> = {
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
  // 平台内置节点（不入库，仅显示兜底）
  verify: '验证点',
  screenshot: '手动截图',
  manual: '手动截图',
  note: '备注',
};

const state = reactive({
  loaded: false,
  loading: false,
  allGroups: [] as AtomGroup[], // 全量（含禁用）——管理页
});

async function load(force = false) {
  if (state.loading || (state.loaded && !force)) return;
  state.loading = true;
  try {
    const res = await getActionAtomApi();
    state.allGroups = res.groups;
    state.loaded = true;
  } finally {
    state.loading = false;
  }
}

/** 面板/插入弹窗用：仅启用项，空组隐藏 */
const enabledGroups = computed<AtomGroup[]>(() =>
  state.allGroups
    .map((g) => ({ ...g, actions: g.actions.filter((a) => a.enabled) }))
    .filter((g) => g.actions.length > 0),
);

function byCode(code: string): undefined | AtomAction {
  for (const g of state.allGroups) {
    const hit = g.actions.find((a) => a.code === code);
    if (hit) return hit;
  }
  return undefined;
}

function nameOf(code: string): string {
  return byCode(code)?.name ?? BUILTIN_TYPE_NAMES[code] ?? code;
}

function isVerify(code: string): boolean {
  return byCode(code)?.verify ?? false;
}

export function useAtomActions() {
  return {
    state,
    load,
    enabledGroups,
    byCode,
    nameOf,
    isVerify,
    importYaml: importActionAtomApi,
    updateAtom: updateActionAtomApi,
    moveAtom: moveActionAtomApi,
    deleteAtom: deleteActionAtomApi,
  };
}
