<script lang="ts" setup>
import { computed } from 'vue';

import androidIcon from '#/asset/os-icons/android.svg';
import appleIcon from '#/asset/os-icons/apple.svg';
import harmonyIcon from '#/asset/os-icons/harmonyos.svg';
import linuxIcon from '#/asset/os-icons/linux.svg';
import windowsIcon from '#/asset/os-icons/windows.svg';

import { getDeviceTypeText } from './common';

/**
 * 机器类型 / 设备类型：小图标 + 类型名称
 * Mac 与 iOS 同属 Apple，鸿蒙移动与鸿蒙 PC 共用鸿蒙标志；未知类型只显示名称
 */
const props = withDefaults(
  defineProps<{
    type?: null | string;
  }>(),
  { type: '' },
);

const DEVICE_TYPE_ICONS: Record<string, string> = {
  android: androidIcon,
  harmony_mobile: harmonyIcon,
  harmony_pc: harmonyIcon,
  ios: appleIcon,
  linux: linuxIcon,
  mac: appleIcon,
  windows: windowsIcon,
};

const icon = computed(() => DEVICE_TYPE_ICONS[props.type ?? '']);
const text = computed(() => getDeviceTypeText(props.type ?? ''));
</script>

<template>
  <span class="device-type-label">
    <img v-if="icon" :src="icon" class="device-type-icon" alt="" />
    <span>{{ text }}</span>
  </span>
</template>

<style scoped>
.device-type-label {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  vertical-align: middle;
  white-space: nowrap;
}

.device-type-icon {
  display: block;
  flex: none;
  width: auto;
  height: 16px;
}
</style>
