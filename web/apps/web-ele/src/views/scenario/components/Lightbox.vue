<!-- apps/web-ele/src/views/scenario/components/Lightbox.vue -->
<!-- 截图灯箱：全屏 overlay + 大图 contain + 底部信息条 + 多图缩略条；Esc/点击空白关闭，body 滚动锁定。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';

const props = defineProps<{
  /** 附加截图（extra_shots），有值时显示缩略条可切换主图 */
  extra?: { url?: null | string; user: string }[];
  /** 信息条内容摘要：user · 类型 · 内容 */
  meta?: string;
  /** 左上/信息条中的步骤标识，如 STEP 03 */
  title?: string;
  /** 主图地址 */
  url: string;
}>();
const emit = defineEmits<{ close: [] }>();

const shots = computed(() => {
  const list: { url: string; user: string }[] = [{ url: props.url, user: '' }];
  (props.extra || []).forEach((x) => {
    if (x.url) list.push({ url: x.url as string, user: x.user });
  });
  return list;
});
const idx = ref(0);
watch(
  () => props.url,
  () => {
    idx.value = 0;
  },
);
const cur = computed(() => shots.value[idx.value] ?? shots.value[0]);

let prevOverflow = '';

function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    // capture 阶段截获，避免 Esc 同时冒泡触发编辑器的关闭抽屉
    e.stopPropagation();
    emit('close');
  } else if (e.key === 'ArrowRight' && idx.value < shots.value.length - 1) {
    idx.value += 1;
  } else if (e.key === 'ArrowLeft' && idx.value > 0) {
    idx.value -= 1;
  }
}

onMounted(() => {
  document.addEventListener('keydown', onKey, true);
  prevOverflow = document.body.style.overflow;
  document.body.style.overflow = 'hidden';
});
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKey, true);
  document.body.style.overflow = prevOverflow;
});
</script>

<template>
  <Teleport to="body">
    <div class="lb-ov" @click.self="emit('close')">
      <button class="lb-x" title="关闭" @click="emit('close')">✕</button>
      <div class="lb-stage" @click.self="emit('close')">
        <img :src="cur?.url" class="lb-img" :alt="meta || title" />
      </div>
      <!-- 底部信息条：STEP n · user · 类型 · 内容摘要 -->
      <div class="lb-cap">
        <span v-if="title" class="lb-step">{{ title }}</span>
        <span v-if="meta">{{ meta }}</span>
      </div>
      <div v-if="shots.length > 1" class="lb-thumbs">
        <button
          v-for="(s, i) in shots"
          :key="i"
          class="lb-thumb"
          :class="{ on: i === idx }"
          :title="s.user ? `user${s.user}` : '主图'"
          @click="idx = i"
        >
          <img :src="s.url" alt="" />
          <span v-if="s.user" class="lb-u">{{ s.user }}</span>
        </button>
      </div>
      <div class="lb-hint">
        点击空白处或按 Esc 关闭{{ shots.length > 1 ? '，←/→ 切换截图' : '' }}
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 视觉对齐原型 .lb-ov / .lb-cap / .lb-img */
.lb-ov {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: rgb(10 14 22 / 82%);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  animation: lb-fade 0.15s;
}

@keyframes lb-fade {
  from {
    opacity: 0;
  }

  to {
    opacity: 1;
  }
}

.lb-stage {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 0;
  padding: 0 24px;
}

.lb-img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  border-radius: 6px;
  background: #fff;
  box-shadow: 0 20px 60px rgb(0 0 0 / 50%);
}

.lb-cap {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  max-width: 90vw;
  padding: 0 16px;
  font-size: 13px;
  color: #cfd6e0;
}

.lb-step {
  font-family: 'JetBrains Mono', 'Cascadia Code', Consolas, monospace;
  color: #e6e9ef;
  font-weight: 600;
}

.lb-x {
  position: absolute;
  top: 16px;
  right: 20px;
  width: 36px;
  height: 36px;
  border: none;
  border-radius: 50%;
  background: rgb(255 255 255 / 12%);
  color: #e6e9ef;
  font-size: 16px;
  cursor: pointer;
}

.lb-x:hover {
  background: rgb(255 255 255 / 24%);
}

.lb-thumbs {
  display: flex;
  gap: 8px;
  max-width: 90vw;
  padding: 4px;
  overflow-x: auto;
}

.lb-thumb {
  position: relative;
  flex: none;
  height: 48px;
  padding: 0;
  overflow: hidden;
  border: 2px solid transparent;
  border-radius: 4px;
  background: none;
  cursor: pointer;
  opacity: 0.65;
}

.lb-thumb.on {
  border-color: #409eff;
  opacity: 1;
}

.lb-thumb img {
  height: 100%;
  object-fit: cover;
  display: block;
}

.lb-u {
  position: absolute;
  right: 2px;
  bottom: 2px;
  padding: 0 4px;
  border-radius: 3px;
  background: rgb(0 0 0 / 55%);
  color: #fff;
  font-size: 10px;
  line-height: 14px;
}

.lb-hint {
  font-size: 12px;
  color: #8a93a2;
  user-select: none;
}
</style>
