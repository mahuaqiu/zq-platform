import type {
  InputEventPayload,
  ScreenSize,
  WebSocketCloseInfo,
  WebSocketStatus,
} from '../types';

import { onUnmounted, ref, shallowRef } from 'vue';

import { ElMessage } from 'element-plus';

import { buildWebSocketUrl, resolveScreenSize } from '../utils';
import { detectFrameType, FrameType } from '../utils/stream';
import { useMJPEGRenderer } from './useMJPEGRenderer';
import { useMseDecoder } from './useMseDecoder';

const MAX_RETRIES = 3;
const RETRY_INTERVAL = 2000; // 2秒
const IDLE_TIMEOUT = 900_000; // 15分钟 = 900秒

export function useWebSocket() {
  const status = ref<WebSocketStatus>('disconnected');
  const screenshotBase64 = ref('');
  const screenSize = ref<ScreenSize>({ width: 0, height: 0 });
  const fps = ref(0);
  const closeInfo = ref<null | WebSocketCloseInfo>(null);
  const errorMessage = ref('');
  const waitingUnlock = ref(false);
  const hasReceivedFrame = ref(false);

  // 是否为用户主动点击"断开"。主动断开的语义是完全断开：画面清空、
  // 操作禁用、通知 Worker 停止常驻会话；而推流失败导致的断开仍保留
  // 鸿蒙截图兜底 + 操作触发出图的能力，重连后自动复位。
  const userDisconnected = ref(false);
  // 是否为空闲超时断开（前端 15 分钟自断，或 Worker 空闲回收以
  // reason="idle_timeout" 正常关闭）。用于断开提示给出专门文案，
  // 与推流失败/异常断开区分；新连接建立时复位。
  const idleDisconnected = ref(false);

  let ws: null | WebSocket = null;
  let websocketGeneration = 0;
  let retryCount = 0;
  let fpsFrameCount = 0;
  let fpsLastSecond = 0;
  let fpsTimer: null | ReturnType<typeof setInterval> = null;
  let idleTimer: null | ReturnType<typeof setTimeout> = null;
  let retryTimer: null | ReturnType<typeof setTimeout> = null;
  let lastActivityTime = Date.now();
  let activityPending = false;
  let binaryMessageQueue: Promise<void> = Promise.resolve();

  // 是否已从 worker 的 meta 文本帧拿到真机原生分辨率作为坐标基准。
  // 鸿蒙推流会降采样（推流尺寸≠真机尺寸），此时坐标基准必须用 meta 里的
  // 真机分辨率，而不能用推流图像尺寸；置 true 后不再让图像/视频尺寸覆盖 screenSize。
  let hasMeta = false;

  // worker 是否声明了实时指针输入能力（meta.capabilities.realtime_input）。
  // 仅在能力声明后启用 WS 逐事件注入；否则回退 mouseup 合成 click/swipe 的
  // REST 路径。每次重连先复位，等新 meta 到达再置位。
  const realtimeInput = ref(false);

  // H264 视频元素（由 ScreenDisplay 挂载后通过 attachVideoEl 传入）。
  // MSE/jmuxer 需要绑定 <video> 元素，生命周期归 ScreenDisplay，
  // 解码逻辑归本 hook，故用 shallowRef 持有引用并在就绪时 init decoder。
  const videoEl = shallowRef<HTMLVideoElement | null>(null);

  // 是否处于 H264(MSE) 渲染模式（true 时 ScreenDisplay 渲染 <video>，否则 <img>）
  const videoMode = ref(false);

  // H.264 解码器 (MSE + jmuxer)。
  // 替代原 WebCodecs 方案：WebCodecs VideoDecoder 是 Secure Context-only API，
  // HTTP 内网（非 localhost）下不可用；MSE 无此限制。
  const mseDecoder = useMseDecoder({
    videoEl,
    fps: 10,
    onFallback: () => {
      fallbackToJpeg('MSE/JMuxer 不支持或初始化失败');
    },
    onStreamRebuild: () => {
      // 软重建后请求 Worker 唤醒+新关键帧，静止画面下也能尽快恢复出画。
      try {
        ws?.send(JSON.stringify({ type: 'wake' }));
      } catch {
        // 连接不可用时忽略；后续用户操作会随 activity 恢复
      }
    },
    onRepeatedRebuild: (reason) => {
      fallbackToJpeg(reason);
    },
  });

  // 由 ScreenDisplay 在 <video> 挂载后调用，绑定元素并初始化 MSE 解码器
  // 保存当前绑定的 video 元素和监听器，用于 disconnect 时清理
  let currentVideoEl: HTMLVideoElement | null = null;
  let loadedMetaHandler: (() => void) | null = null;
  let videoErrorHandler: (() => void) | null = null;

  function detachVideoListeners(): void {
    if (currentVideoEl && loadedMetaHandler) {
      currentVideoEl.removeEventListener('loadedmetadata', loadedMetaHandler);
    }
    if (currentVideoEl && videoErrorHandler) {
      currentVideoEl.removeEventListener('error', videoErrorHandler);
    }
    currentVideoEl = null;
    loadedMetaHandler = null;
    videoErrorHandler = null;
  }

  function attachVideoEl(el: HTMLVideoElement | null): void {
    // 先清理之前的监听器
    detachVideoListeners();

    videoEl.value = el;
    if (!el) return;

    // H264 模式下没有 JPEG，无法通过 Image 获取 screenSize。
    // 从 video 的 loadedmetadata 读取视频源尺寸（jmuxer 从 SPS 解析后写入 video）。
    const onLoadedMeta = () => {
      if (!hasMeta && el.videoWidth > 0 && el.videoHeight > 0) {
        screenSize.value = { width: el.videoWidth, height: el.videoHeight };
      }
    };
    el.addEventListener('loadedmetadata', onLoadedMeta);
    currentVideoEl = el;
    loadedMetaHandler = onLoadedMeta;

    // video 元素致命错误（如 MEDIA_ERR_DECODE）不会自动恢复：软重建解码管线，
    // 不动 WebSocket 连接；code=1 是 src 切换时的正常中断，忽略。
    videoErrorHandler = () => {
      const mediaError = el.error;
      if (!mediaError || mediaError.code === 1) return;
      console.warn(
        `[MSE] video 元素错误 code=${mediaError.code} message=${mediaError.message}`,
      );
      mseDecoder.softRebuild(`video error code=${mediaError.code}`);
    };
    el.addEventListener('error', videoErrorHandler);

    if (videoMode.value) {
      mseDecoder.init();
    }
  }

  /**
   * 画面源尺寸变化（首帧、设备转屏）后校正坐标基准，由 ScreenDisplay 在 video resize / img load 时调用。
   * 规则见 utils.resolveScreenSize。
   */
  function syncFrameSize(frame: ScreenSize): void {
    const next = resolveScreenSize(screenSize.value, frame, hasMeta);
    if (next !== screenSize.value) screenSize.value = next;
  }

  // MJPEG 渲染器
  const mjpegRenderer = useMJPEGRenderer();

  // 保存连接参数用于重连
  let savedHost = '';
  let savedPort = 0;
  let savedUdid = '';
  let savedDeviceType = '';
  let savedScreenIndex: number | undefined;
  let savedCodec = 'jpeg';
  let fallbackRequestInProgress = false;

  function fallbackToJpeg(reason: string): void {
    if (fallbackRequestInProgress || savedCodec === 'jpeg') return;
    if (
      savedDeviceType === 'harmony_pc' &&
      /锁屏|解锁后|locked/i.test(reason)
    ) {
      waitingUnlock.value = true;
      console.info('[WebSocket] 鸿蒙 PC 仍处于锁屏等待阶段，解锁后将重新连接 H.264');
      return;
    }
    fallbackRequestInProgress = true;
    console.warn(`[WebSocket] H264 fallback to JPEG: ${reason}`);
    videoMode.value = false;
    mseDecoder.dispose();
    reconnect(
      savedHost,
      savedPort,
      savedUdid,
      savedDeviceType,
      savedScreenIndex,
      'jpeg',
    );
  }

  /**
   * 重置活动时间（用户操作时调用）
   */
  function resetActivityTime(): void {
    lastActivityTime = Date.now();
    activityPending = true;
    sendActivitySignal();
    if (ws && status.value === 'connected') {
      scheduleIdleDisconnect();
    }
  }

  /**
   * 向 Worker 报告用户活动。推流只负责发送画面，不会自动续期空闲时间。
   */
  function sendActivitySignal(): void {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    try {
      ws.send(JSON.stringify({ type: 'activity' }));
      activityPending = false;
    } catch {
      // 连接切换期间发送失败，等下一次 onopen 再补发。
    }
  }

  /**
   * 开始空闲超时检测。使用一次性定时器，避免每分钟轮询带来的延迟。
   */
  function startIdleTimer(): void {
    stopIdleTimer();
    lastActivityTime = Date.now();
    scheduleIdleDisconnect();
  }

  function scheduleIdleDisconnect(): void {
    stopIdleTimer();
    const remaining = Math.max(
      1000,
      IDLE_TIMEOUT - (Date.now() - lastActivityTime),
    );
    idleTimer = setTimeout(() => {
      const elapsed = Date.now() - lastActivityTime;
      if (elapsed >= IDLE_TIMEOUT && ws && status.value === 'connected') {
        // eslint-disable-next-line no-console -- WebSocket 连接诊断日志
        console.log('WebSocket 因 15 分钟无操作已自动断开');
        idleDisconnected.value = true;
        disconnect();
        return;
      }
      if (ws && status.value === 'connected') {
        scheduleIdleDisconnect();
      }
    }, remaining);
  }

  /**
   * 停止超时检测
   */
  function stopIdleTimer(): void {
    if (idleTimer) {
      clearTimeout(idleTimer);
      idleTimer = null;
    }
  }

  function stopRetryTimer(): void {
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
  }

  /**
   * 连接 WebSocket
   */
  function connect(
    host: string,
    port: number,
    udid: string,
    deviceType: string,
    screenIndex?: number,
    codec: string = 'jpeg',
    preserveRetryCount = false,
  ): void {
    const generation = ++websocketGeneration;
    // 新的连接意图清除"用户主动断开"状态。
    userDisconnected.value = false;
    idleDisconnected.value = false;
    // 保存参数用于重连
    savedHost = host;
    savedPort = port;
    savedUdid = udid;
    savedDeviceType = deviceType;
    savedScreenIndex = screenIndex;
    savedCodec = codec;
    if (!preserveRetryCount) {
      retryCount = 0;
      stopRetryTimer();
    }
    if (codec === 'h264') {
      fallbackRequestInProgress = false;
    }

    // 新连接重置坐标基准来源：未收到 meta 前回退用推流尺寸（兼容非鸿蒙平台）。
    hasMeta = false;
    realtimeInput.value = false;
    waitingUnlock.value = false;
    hasReceivedFrame.value = false;

    // eslint-disable-next-line no-console -- WebSocket 连接诊断日志
    console.log(
      `[WebSocket] Connecting to ${host}:${port}, deviceType=${deviceType}, codec=${codec}`,
    );
    binaryMessageQueue = Promise.resolve();

    // 关闭旧连接（使用 code=1000 表示正常关闭，不触发自动重连）
    if (ws) {
      const oldWs = ws;
      ws = null;
      oldWs.close(1000);
    }

    // 根据 codec 决定渲染模式：H264 → <video>(MSE)，JPEG/MJPEG → <img>
    const isH264 = codec === 'h264';
    if (isH264) {
      // 进入 MSE 模式前先销毁旧的 jmuxer 实例，避免重复初始化
      // 10fps 只作为没有可靠时间信息时的兜底帧率；鸿蒙分支会按消息到达
      // 间隔生成媒体时长，Windows 仍沿用原有固定时长逻辑。
      mseDecoder.setFrameRate(10);
      mseDecoder.setPlaybackProfile(
        deviceType === 'harmony_mobile' || deviceType === 'harmony_pc'
          ? 'harmony'
          : 'default',
      );
      mseDecoder.dispose();
    }
    videoMode.value = isH264;

    status.value = 'connecting';
    errorMessage.value = '';
    closeInfo.value = null;

    const url = buildWebSocketUrl(
      host,
      port,
      udid,
      deviceType,
      screenIndex,
      codec,
    );
    const socket = new WebSocket(url);
    ws = socket;
    socket.binaryType = 'arraybuffer';
    let connectionRejected = false;

    socket.addEventListener('open', () => {
      if (generation !== websocketGeneration) return;
      status.value = 'connected';
      retryCount = 0;
      fpsFrameCount = 0;
      fpsLastSecond = Date.now();
      startFpsTimer();
      startIdleTimer(); // 启动超时检测
      if (activityPending) {
        sendActivitySignal();
      }

      // H264 模式：连接建立后初始化 MSE 解码器（此时 video 元素应已通过 attachVideoEl 绑定）
      if (isH264) {
        mseDecoder.init();
      }
    });

    const processBinaryFrame = (
      arrayBuffer: ArrayBuffer,
      receivedAt = performance.now(),
    ): void => {
      if (
        !arrayBuffer ||
        arrayBuffer.byteLength === 0 ||
        generation !== websocketGeneration
      ) {
        return;
      }

      const frameType = detectFrameType(arrayBuffer);
      hasReceivedFrame.value = true;
      waitingUnlock.value = false;
      switch (frameType) {
        case FrameType.H264: {
          mseDecoder.feedFrame(arrayBuffer, receivedAt);
          break;
        }

        case FrameType.MJPEG: {
          mjpegRenderer.render(arrayBuffer);
          break;
        }

        // FrameType.JPEG 与默认分支一致
        default: {
          const blob = new Blob([arrayBuffer], { type: 'image/jpeg' });
          const url = URL.createObjectURL(blob);

          if (
            screenshotBase64.value &&
            screenshotBase64.value.startsWith('blob:')
          ) {
            URL.revokeObjectURL(screenshotBase64.value);
          }

          screenshotBase64.value = url;

          if (!hasMeta) {
            const img = new Image();
            img.addEventListener('load', () => {
              if (!hasMeta) {
                screenSize.value = { width: img.width, height: img.height };
              }
            });
            img.src = url;
          }
          break;
        }
      }

      fpsFrameCount++;
    };

    socket.addEventListener('message', (event) => {
      if (generation !== websocketGeneration) return;
      // 文本帧：worker 在流开头下发的 JSON 元数据，用于携带真机原生分辨率、
      // 编解码回退通知与锁屏等待状态。
      if (typeof event.data === 'string') {
        try {
          const meta = JSON.parse(event.data);
          if (meta && meta.type === 'connection_rejected') {
            connectionRejected = true;
            errorMessage.value = meta.message || 'WebSocket 连接被 Worker 拒绝';
            ElMessage.error(errorMessage.value);
            return;
          }
          if (meta && meta.type === 'codec_fallback' && meta.codec === 'jpeg') {
            fallbackToJpeg(meta.reason || 'Worker H264 链路不可用');
            return;
          }
          if (meta && meta.type === 'waiting_unlock') {
            // 鸿蒙设备锁屏时 Worker 会等待解锁后再推流，持续显示锁屏说明。
            waitingUnlock.value = true;
            if (deviceType !== 'harmony_pc') {
              ElMessage.warning(meta.message || '设备已锁屏，解锁后自动开始推流');
            }
            return;
          }
          if (
            meta &&
            meta.type === 'meta' &&
            meta.width > 0 &&
            meta.height > 0
          ) {
            screenSize.value = { width: meta.width, height: meta.height };
            hasMeta = true;
          }
          // 能力协商：worker 在 meta 帧上携带 capabilities（向后兼容，旧 worker
          // 无该字段时保持 false，走 REST 回退路径）。
          if (meta && meta.capabilities?.realtime_input) {
            realtimeInput.value = true;
            // eslint-disable-next-line no-console -- WebSocket 连接诊断日志
            console.log('[WebSocket] worker 支持实时指针输入，启用 WS 事件流');
          }
        } catch (error) {
          console.warn('[WebSocket] 解析 meta 文本帧失败:', error);
        }
        return;
      }
      // 少数浏览器或旧 WebView 即使设置了 binaryType，也会把二进制帧交付为 Blob。
      // 先转换后重新走同一个处理分支，避免把 H.264 误判为 JPEG/Unknown。
      if (typeof Blob !== 'undefined' && event.data instanceof Blob) {
        const blob = event.data;
        const receivedAt = performance.now();
        binaryMessageQueue = binaryMessageQueue
          .then(async () => {
            const arrayBuffer = await blob.arrayBuffer();
            if (generation !== websocketGeneration) return;
            processBinaryFrame(arrayBuffer, receivedAt);
          })
          .catch((error) => {
            if (generation === websocketGeneration) {
              console.error('[WebSocket] 二进制 Blob 转换失败:', error);
            }
          });
        return;
      }

      if (event.data instanceof ArrayBuffer) {
        const arrayBuffer = event.data;
        const receivedAt = performance.now();
        binaryMessageQueue = binaryMessageQueue
          .then(() => {
            processBinaryFrame(arrayBuffer, receivedAt);
          })
          .catch((error) => {
            if (generation === websocketGeneration) {
              console.error('[WebSocket] 二进制帧处理失败:', error);
            }
          });
      }
    });

    socket.addEventListener('close', (event) => {
      if (generation !== websocketGeneration) return;
      if (ws === socket) {
        ws = null;
      }
      stopFpsTimer();
      stopIdleTimer(); // 停止超时检测
      status.value = 'disconnected';
      closeInfo.value = { code: event.code, reason: event.reason };
      // Worker 空闲回收以 reason="idle_timeout" 正常关闭（code 1000 不会触发
      // 自动重连），与前端 15 分钟自断共用"长时间未操作"断开文案。
      if (event.code === 1000 && event.reason === 'idle_timeout') {
        idleDisconnected.value = true;
      }

      // eslint-disable-next-line no-console -- WebSocket 连接诊断日志
      console.log(
        `[WebSocket] Connection closed: code=${event.code}, reason=${event.reason}, retryCount=${retryCount}`,
      );
      if (connectionRejected) {
        status.value = 'error';
        errorMessage.value ||= 'WebSocket 连接被 Worker 拒绝';
        return;
      }
      // 非正常关闭时尝试重连
      if (event.code !== 1000 && retryCount < MAX_RETRIES) {
        retryCount++;
        const retryGeneration = generation;
        retryTimer = setTimeout(() => {
          retryTimer = null;
          if (
            retryGeneration === websocketGeneration &&
            retryCount <= MAX_RETRIES
          ) {
            // eslint-disable-next-line no-console -- WebSocket 连接诊断日志
            console.log(
              `[WebSocket] Attempting reconnect #${retryCount} with codec=${savedCodec}`,
            );
            connect(
              savedHost,
              savedPort,
              savedUdid,
              savedDeviceType,
              savedScreenIndex,
              savedCodec,
              true,
            );
          }
        }, RETRY_INTERVAL);
      } else if (event.code !== 1000 && retryCount >= MAX_RETRIES) {
        // 达到最大重试次数后显示错误
        ElMessage.error('WebSocket 连接失败，已尝试重连 3 次，请检查设备状态');
      }
    });

    socket.addEventListener('error', (event) => {
      if (generation !== websocketGeneration || connectionRejected) return;
      status.value = 'error';
      errorMessage.value = 'WebSocket 连接失败';
      console.error(`[WebSocket] Error:`, event);
    });
  }

  /**
   * 发送实时指针输入事件（fire-and-forget，不等待响应）。
   * 仅当 worker 声明 realtime_input 能力且连接打开时发送，返回是否真正发出。
   * 消息格式与 worker server.py 约定：{type:'input', action, button, x, y, ...}
   */
  function sendInput(payload: InputEventPayload): boolean {
    if (!ws || ws.readyState !== WebSocket.OPEN || !realtimeInput.value) {
      return false;
    }
    try {
      ws.send(JSON.stringify({ type: 'input', ...payload }));
      return true;
    } catch {
      return false;
    }
  }

  /**
   * 断开连接
   * @param manual 用户主动点击"断开"时为 true：置位 userDisconnected，
   * 页面据此清空画面并禁用操作。空闲超时、组件卸载等自动断开不算。
   */
  function disconnect(manual = false): void {
    websocketGeneration++;
    userDisconnected.value = manual;
    realtimeInput.value = false;
    stopRetryTimer();
    if (ws) {
      retryCount = MAX_RETRIES; // 阻止自动重连
      const socket = ws;
      ws = null;
      socket.close(1000);
    }
    stopFpsTimer();
    stopIdleTimer();
    // 释放 MSE 解码器资源
    mseDecoder.dispose();
    videoMode.value = false;

    // 清理 video 元素的事件监听器，防止内存泄漏
    detachVideoListeners();
    videoEl.value = null;

    status.value = 'disconnected';
    waitingUnlock.value = false;
    hasReceivedFrame.value = false;
  }

  /**
   * 重新连接
   */
  function reconnect(
    host: string,
    port: number,
    udid: string,
    deviceType: string,
    screenIndex?: number,
    codec: string = 'jpeg',
  ): void {
    // eslint-disable-next-line no-console -- WebSocket 连接诊断日志
    console.log(`[WebSocket] Reconnecting with codec=${codec}`);
    retryCount = 0;
    connect(host, port, udid, deviceType, screenIndex, codec);
  }

  /**
   * 开始帧率计算
   */
  function startFpsTimer(): void {
    fpsTimer = setInterval(() => {
      const now = Date.now();
      const elapsedSeconds = (now - fpsLastSecond) / 1000;
      if (elapsedSeconds >= 1) {
        fps.value = Math.round(fpsFrameCount / elapsedSeconds);
        fpsFrameCount = 0;
        fpsLastSecond = now;
      }
    }, 1000);
  }

  /**
   * 停止帧率计算
   */
  function stopFpsTimer(): void {
    if (fpsTimer) {
      clearInterval(fpsTimer);
      fpsTimer = null;
    }
    fps.value = 0;
  }

  // 组件卸载时断开连接
  onUnmounted(() => {
    disconnect();
    // 释放 blob URL
    if (screenshotBase64.value && screenshotBase64.value.startsWith('blob:')) {
      URL.revokeObjectURL(screenshotBase64.value);
    }
  });

  return {
    status,
    userDisconnected,
    idleDisconnected,
    screenshotBase64,
    screenSize,
    fps,
    closeInfo,
    errorMessage,
    waitingUnlock,
    hasReceivedFrame,
    videoMode,
    realtimeInput,
    connect,
    disconnect,
    reconnect,
    resetActivityTime,
    attachVideoEl,
    syncFrameSize,
    sendInput,
  };
}
