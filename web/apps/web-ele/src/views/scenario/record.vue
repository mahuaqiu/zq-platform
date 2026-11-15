<!-- apps/web-ele/src/views/scenario/record.vue -->
<script setup lang="ts">
import type { DebugActionParams } from '#/api/core/env-machine';
import type { Scenario, ScenarioStep } from '#/api/core/scenario';

import { computed, markRaw, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';
import { useTabs } from '@vben/hooks';

import {
  ElButton, ElCard, ElMessage, ElMessageBox, ElTable, ElTableColumn, ElTag,
} from 'element-plus';

import { debugDeviceActionApi } from '#/api/core/env-machine';
import {
  deleteScenarioApi, getScenarioDetailApi, insertSnapshotApi, keepaliveApi, stopRecordApi,
} from '#/api/core/scenario';
import { createNotificationWebSocket } from '#/api/core/websocket';
import { requestClient } from '#/api/request';

import ScreenDisplay from '../device-debug/components/ScreenDisplay.vue';
import { useScreenInteraction } from '../device-debug/hooks/useScreenInteraction';
import { useWebSocket } from '../device-debug/hooks/useWebSocket';
import { typeLabel } from './components/scenarioTypes';

defineOptions({ name: 'ScenarioRecord' });

const route = useRoute();
const router = useRouter();
const tabs = useTabs();
const scenarioId = route.params.id as string;

const scenario = ref<Scenario | null>(null);
const activeUser = ref('A');
const remainingSeconds = ref(30 * 60);
const recSeconds = ref(0);
const steps = ref<ScenarioStep[]>([]);
const wsNotif = ref<ReturnType<typeof createNotificationWebSocket> | null>(null);

type UserConn = {
  user: string; machineId: string; ip: string; port: string;
  deviceType: string; deviceId: string;
  ws: ReturnType<typeof useWebSocket>;
  interaction: ReturnType<typeof useScreenInteraction>;
  screenRef: any;
};
const conns = ref<Record<string, UserConn>>({});
// 当前激活的连接（模板内多次访问；v-if 收窄以通过 noUncheckedIndexedAccess）
const activeConn = computed(() => conns.value[activeUser.value]);

function fmt(s: number) {
  return [s / 3600 | 0, (s / 60 | 0) % 60, s % 60].map((n) => String(n | 0).padStart(2, '0')).join(':');
}

async function loadDetail() {
  scenario.value = await getScenarioDetailApi(scenarioId);
  activeUser.value = scenario.value?.users_config[0]?.user || 'A';
}

function connectUser(user: string) {
  const m = (scenario.value?.machines || {})[user];
  if (!m) return;
  const ws = useWebSocket();
  const interaction = useScreenInteraction(ws.screenSize, {
    sendInput: ws.sendInput,
    realtimeInput: ws.realtimeInput,
    isPcDevice: computed(() => ['harmony_pc', 'mac', 'windows'].includes(m.device_type)),
  });
  // markRaw：避免 conns 深层 reactive 把 ws/interaction 内的 ref 自动解包，
  // 否则模板里 `.value` 取到 undefined（refs 只有在 reactive 代理上访问才会解包）。
  conns.value[user] = markRaw({
    user, machineId: m.id, ip: m.ip, port: String(m.port),
    deviceType: m.device_type, deviceId: m.device_sn || m.id,
    ws, interaction, screenRef: ref(null),
  });
  const codec = ['windows', 'harmony_mobile', 'harmony_pc'].includes(m.device_type) ? 'h264' : 'jpeg';
  ws.connect(m.ip, Number(m.port), m.device_sn || m.id, m.device_type, undefined, codec);
}

function switchUser(user: string) {
  if (activeUser.value === user) return;
  activeUser.value = user;
}

// ---- legacy 平台(iOS/Android): 先截图后动作，再 POST steps/batch ----
// handleDragEnd 只返回 { type, params }，不向设备派发（与 device-debug/index.vue 一致，
// 派发由页面层完成），因此这里按「截图 → REST 下发动作 → 记录步骤」三步走。
// 动作走 debugDeviceActionApi（与 device-debug 页 click/swipe 同通道）；
// 不用 conn.ws.sendInput —— 那是 WS 实时指针通道，legacy 平台 realtimeInput=false 不可用。
async function recordLegacyStep(user: string, machineId: string, action: DebugActionParams) {
  const name = typeLabel(action.action_type);
  // ① 操作前画面：失败则该步骤丢失（仅提示不中断页面，动作仍下发保持设备与画面同步）
  let b64: string | undefined;
  try {
    const shot = await debugDeviceActionApi(machineId, { action_type: 'screenshot', params: {} });
    b64 = (shot.result as any)?.screenshot_base64;
    if (!b64) throw new Error('empty screenshot');
  } catch {
    b64 = undefined;
    ElMessage.error(`操作前截图失败，「${name}」步骤丢失`);
  }
  // ② 向设备派发动作（用户已在屏幕上完成手势，失败只提示不中断页面）
  try {
    await debugDeviceActionApi(machineId, { action_type: action.action_type, params: action.params });
  } catch {
    ElMessage.error(`「${name}」动作下发失败，请检查设备连接`);
  }
  // ③ 记录步骤（截图失败时已提示步骤丢失，跳过 POST）
  if (!b64) return;
  try {
    await requestClient.post(`/api/core/scenario/${scenarioId}/steps/batch`, {
      steps: [{ user, action_type: action.action_type, action_params: action.params, screenshot_b64: b64 }],
    });
  } catch {
    ElMessage.error(`「${name}」步骤记录失败`);
  }
}

function handlePointerDown(user: string, event: PointerEvent) {
  const conn = conns.value[user];
  if (!conn) return;
  const handled = conn.interaction.rtPointerDown(event);
  if (!handled) {
    // legacy: 由 handlePointerUp 合成 click/swipe 后走 recordLegacyStep
    conn.interaction.handleDragStart(event);
  }
}

async function handlePointerUp(user: string, event: PointerEvent) {
  const conn = conns.value[user];
  if (!conn) return;
  const flushed = conn.interaction.rtPointerUp(event);
  if (!flushed) {
    const legacy = conn.interaction.handleDragEnd(event);
    if (legacy?.type === 'click') {
      // handleDragEnd 返回类型里 params 是联合（非可辨识联合），按 type 收窄后需断言，
      // 与 device-debug/index.vue 的 `result.params as { x: number; y: number }` 同款
      const clickParams = legacy.params as { x: number; y: number };
      await recordLegacyStep(user, conn.machineId, {
        action_type: 'click', params: { x: clickParams.x, y: clickParams.y },
      });
    } else if (legacy?.type === 'swipe') {
      await recordLegacyStep(user, conn.machineId, {
        action_type: 'swipe', params: legacy.params,
      });
    }
  }
}

// ---- 实时指针流事件（模板内联访问 conns[activeUser] 无法通过类型收窄，收敛到脚本侧） ----
function handlePointerMove(user: string, event: PointerEvent) {
  conns.value[user]?.interaction.rtPointerMove(event);
}

function handlePointerCancel(user: string) {
  conns.value[user]?.interaction.rtPointerCancel();
}

function handlePointerLeave(user: string) {
  conns.value[user]?.interaction.rtPointerLeave();
}

function handleWheel(user: string, event: WheelEvent) {
  conns.value[user]?.interaction.rtWheel(event);
}

function handleContextMenu(user: string) {
  conns.value[user]?.interaction.rtContextMenu();
}

async function insertSnapshot() {
  try {
    const res = await insertSnapshotApi(scenarioId);
    if (res.errors && Object.keys(res.errors).length) {
      ElMessage.warning(`部分设备截图失败: ${Object.keys(res.errors).join(', ')}`);
    } else {
      ElMessage.success('已插入步骤：一次捕获全部设备画面');
    }
  } catch {
    ElMessage.error('插入步骤失败，请重试');
  }
}

// 备注截图：优先取当前 Tab 推流的当前画面（screenshotBase64 是 MJPEG 帧的 blob URL，
// 需转回 base64 才能作为 screenshot_b64 提交）；h264 模式下无 MJPEG 帧（值为空），
// 降级走 debug 通道截图（同 legacy 路径 handleDragEnd 前截图的做法）；再失败返回 null，
// 备注不带截图继续提交。
async function captureScreenB64(): Promise<null | string> {
  const conn = conns.value[activeUser.value];
  if (!conn) return null;
  const url = conn.ws.screenshotBase64.value;
  if (url && url.startsWith('blob:')) {
    try {
      const blob = await (await fetch(url)).blob();
      const b64 = await new Promise<null | string>((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(',')[1] || null);
        reader.onerror = () => resolve(null);
        reader.readAsDataURL(blob);
      });
      if (b64) return b64;
    } catch { /* blob 读取失败，降级走 debug 通道 */ }
  }
  try {
    const shot = await debugDeviceActionApi(conn.machineId, { action_type: 'screenshot', params: {} });
    return (shot.result as any)?.screenshot_base64 || null;
  } catch {
    return null;
  }
}

// 插入备注：当前 Tab 用户 + 当前设备画面。steps/batch 端点会向创建者广播
// scenario_step WS（见 backend api.py add_steps_batch），操作流随推送自动刷新。
async function insertNote() {
  let text = '';
  try {
    ({ value: text } = await ElMessageBox.prompt(
      `备注将写入 user${activeUser.value} 的操作流，并附带当前设备画面。`,
      '插入备注',
      { inputPlaceholder: '备注内容…', inputType: 'textarea', inputValue: '' },
    ));
  } catch {
    return; // 取消（ElMessageBox reject），零副作用
  }
  text = text.trim();
  if (!text) {
    ElMessage.warning('备注内容不能为空');
    return;
  }
  const screenshotB64 = await captureScreenB64();
  try {
    await requestClient.post(`/api/core/scenario/${scenarioId}/steps/batch`, {
      steps: [{
        user: activeUser.value, source: 'manual', action_type: 'note',
        action_params: { text }, screenshot_b64: screenshotB64, client_time: Date.now(),
      }],
    });
    ElMessage.success('已插入备注');
  } catch {
    ElMessage.error('备注提交失败，请重试');
  }
}

// 确认取消（ElMessageBox reject）用 .catch 吞掉，与 scenario/list.vue 的写法一致
function finishSave() {
  ElMessageBox.confirm(
    `已录制 ${steps.value.length} 个操作。保存后可在列表编辑/导出。`, '结束录制',
    { type: 'info' },
  )
    .then(async () => {
      await stopRecordApi(scenarioId, true);
      teardownLocal();
      ElMessage.success('录制已结束，设备已释放。请标注后保存场景');
      await router.push(`/scenario/edit/${scenarioId}`);
      // 关掉录制标签页：页面已结束，避免标签残留（再点开也不再进入录制态）
      await tabs.closeTabByKey(`/scenario/record/${scenarioId}`);
    })
    .catch(() => {});
}

function abandonExit() {
  ElMessageBox.confirm(
    '已录制的操作与全部截图将不保存，占用的设备将立即释放。', '放弃本次录制？',
    { type: 'warning' },
  )
    .then(async () => {
      await stopRecordApi(scenarioId, true);
      // 设计 §2 状态机：放弃 → 软删，不出现在列表（与列表页 abandon 行为一致）
      await deleteScenarioApi(scenarioId);
      teardownLocal();
      ElMessage.success('已放弃本次录制，设备已释放');
      await router.push('/scenario/list');
      await tabs.closeTabByKey(`/scenario/record/${scenarioId}`);
    })
    .catch(() => {});
}

let keepTimer: ReturnType<typeof setInterval> | null = null;
let recTimer: ReturnType<typeof setInterval> | null = null;

/** 结束/放弃后立即停掉本页的活动（计时器/心跳/通知 WS/投屏连接），不等卸载钩子 */
function teardownLocal() {
  if (keepTimer) { clearInterval(keepTimer); keepTimer = null; }
  if (recTimer) { clearInterval(recTimer); recTimer = null; }
  wsNotif.value?.close?.();
  Object.values(conns.value).forEach((c) => c.ws.disconnect());
}

// 接通 H264(MSE) 视频渲染（同 device-debug/index.vue 的 watch(videoMode) 模式）：
// 激活连接进入 h264 模式后 ScreenDisplay 才渲染 <video>，等 nextTick ref 就绪后
// 把 video 元素绑定给「该连接自己的」useWebSocket 解码器。activeUser 切换也要重绑：
// 切回 h264 连接时 <video> 是新元素，而各连接的解码器只认自己 attach 过的元素。
watch(
  [() => conns.value[activeUser.value]?.ws.videoMode.value, activeUser],
  async () => {
    await nextTick();
    const conn = conns.value[activeUser.value];
    if (!conn) return;
    conn.ws.attachVideoEl(conn.screenRef?.videoRef ?? null);
  },
  { immediate: true },
);

onMounted(async () => {
  await loadDetail();
  // 防呆：场景已 saved（结束保存后遗留/重开的标签页）不再进入录制态，直接去编辑页
  if (scenario.value?.status === 'saved') {
    router.replace(`/scenario/edit/${scenarioId}`);
    return;
  }
  scenario.value?.users_config.forEach((u) => connectUser(u.user));
  // 心跳 + 占用倒计时
  keepTimer = setInterval(async () => {
    try {
      const res = await keepaliveApi(scenarioId);
      remainingSeconds.value = res.remaining_seconds;
      if (res.expired) {
        ElMessage.error('设备占用已达 30 分钟上限，设备已自动释放');
        teardownLocal();
        await router.push('/scenario/list');
        await tabs.closeTabByKey(`/scenario/record/${scenarioId}`);
      }
    } catch { /* 网络抖动忽略，下轮重试 */ }
  }, 10_000);
  recTimer = setInterval(() => { recSeconds.value += 1; }, 1000);
  // worker 回传步骤的实时推送
  // 信封已核实：后端 manager.broadcast_to_group 原样发送 dict，
  // 顶层即 {"type":"scenario_step","message":...,"data":{scenario_id, added}}。
  wsNotif.value = createNotificationWebSocket({
    onMessage: (msg: any) => {
      if (msg?.type === 'scenario_step' && msg.data?.scenario_id === scenarioId) {
        getScenarioDetailApi(scenarioId).then((d) => {
          // 后端按 seq 升序返回，反转后最新步骤在顶部（与页面文案承诺一致）
          steps.value = [...(d.steps || [])].reverse();
        });
      }
    },
  });
  wsNotif.value.connect();
});

onBeforeUnmount(teardownLocal);
</script>

<template>
  <Page auto-content-height>
    <ElCard class="mb-3">
      <div class="flex items-center gap-4">
        <ElButton text @click="abandonExit">← </ElButton>
        <span class="text-base font-semibold">{{ scenario?.name }}</span>
        <ElTag type="danger"><span class="mr-1 inline-block size-1.5 animate-pulse rounded-full bg-red-500"></span>录制中</ElTag>
        <span class="font-mono text-lg">{{ fmt(recSeconds) }}</span>
        <div class="flex-1"></div>
        <span class="text-xs text-gray-400">
          设备占用 · 自动续期中 · 剩余 <span class="font-mono">{{ fmt(remainingSeconds) }}</span>
        </span>
        <ElButton type="danger" plain @click="abandonExit">放弃退出</ElButton>
        <ElButton type="danger" @click="finishSave">结束并保存</ElButton>
      </div>
    </ElCard>

    <div class="mb-3 flex gap-2 overflow-x-auto">
      <div v-for="(conn, user) in conns" :key="user"
           class="flex cursor-pointer items-center gap-2 rounded-lg border bg-white px-4 py-2 text-sm"
           :class="user === activeUser ? 'border-blue-400 bg-blue-50 font-semibold' : ''"
           @click="switchUser(user)">
        <span class="flex size-6 items-center justify-center rounded-full text-xs font-bold text-white"
              :style="{ background: user === 'A' ? '#409EFF' : user === 'B' ? '#67C23A' : '#8B5CF6' }">
          {{ user }}
        </span>
        user{{ user }}
        <ElTag size="small">{{ scenario?.users_config.find((u) => u.user === user)?.tag }}</ElTag>
        <span class="text-xs text-gray-400">{{ conn.ip }}</span>
      </div>
    </div>

    <!-- 左右分栏：远程桌面居左，操作流居右（消除缩放后两侧空白） -->
    <div class="flex items-start gap-3">
      <div class="min-w-0 flex-1">
        <ElCard class="mb-3">
          <div class="px-3 py-2 text-sm font-semibold">
            {{ activeUser }} · {{ conns[activeUser]?.deviceType }} · {{ conns[activeUser]?.ip }}
          </div>
          <div class="bg-black" style="height: 50vh">
            <ScreenDisplay
              v-if="activeConn"
              :key="activeUser"
              :ref="(el: any) => { if (activeConn) activeConn.screenRef = el }"
              :screenshot-url="activeConn.ws.screenshotBase64.value"
              :screen-size="activeConn.ws.screenSize.value"
              :ws-status="activeConn.ws.status.value"
              :mouse-coord="activeConn.interaction.mouseCoord.value"
              :is-in-screen="activeConn.interaction.isInScreen.value"
              :click-indicator="activeConn.interaction.clickIndicator.value"
              :is-dragging="activeConn.interaction.isDragging.value"
              :drag-start="activeConn.interaction.dragStart.value"
              :drag-end="activeConn.interaction.dragEnd.value"
              :video-mode="activeConn.ws.videoMode.value"
              @pointerdown="handlePointerDown(activeUser, $event)"
              @pointerup="handlePointerUp(activeUser, $event)"
              @pointermove="handlePointerMove(activeUser, $event)"
              @pointercancel="handlePointerCancel(activeUser)"
              @pointerleave="handlePointerLeave(activeUser)"
              @wheel="handleWheel(activeUser, $event)"
              @contextmenu="handleContextMenu(activeUser)"
            />
          </div>
        </ElCard>

        <!-- 插入步骤/备注：位于远程桌面下方（新步骤出现在右侧操作流最顶部） -->
        <ElCard>
          <div class="flex items-center gap-3 px-3 py-2">
            <ElButton type="primary" @click="insertSnapshot">📷 插入步骤（截取全部设备）</ElButton>
            <ElButton text @click="insertNote">📝 插入备注（当前设备画面）</ElButton>
            <span class="text-xs text-gray-400">
              场景里 A 操作后、B 收到了提示？点这里一次截取全部设备画面插入步骤 · 新步骤自动出现在右侧操作流最顶部
            </span>
          </div>
        </ElCard>
      </div>

      <ElCard class="w-[460px] shrink-0">
        <div class="flex items-center px-3 py-2">
          <span class="text-sm font-semibold">操作流</span>
          <span class="ml-3 text-xs text-gray-400">已录制 {{ steps.length }} 个操作</span>
        </div>
        <div style="height: calc(50vh + 34px)">
          <ElTable :data="steps" height="100%" size="small">
            <ElTableColumn label="截图" width="100">
              <template #default="{ row }">
                <img v-if="row.screenshot_url" :src="row.screenshot_url" class="h-9 rounded border" />
              </template>
            </ElTableColumn>
            <ElTableColumn prop="user" label="用户" width="60" />
            <ElTableColumn label="操作" width="110">
              <template #default="{ row }">
                <ElTag size="small">{{ typeLabel(row.action_type) }}</ElTag>
              </template>
            </ElTableColumn>
            <ElTableColumn label="内容" min-width="150">
              <template #default="{ row }">
                {{ row.action_params?.target || row.action_params?.value || row.action_params?.text
                  || (row.action_params?.x ? `坐标(${row.action_params.x},${row.action_params.y})` : '') }}
              </template>
            </ElTableColumn>
          </ElTable>
        </div>
        <div class="px-3 pt-2 text-xs text-gray-400">最新在上 · 点击操作类型标签可重新归类 · 每次操作自动截取操作前画面</div>
      </ElCard>
    </div>
  </Page>
</template>
