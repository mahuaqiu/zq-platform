import { describe, expect, it } from 'vitest';

import {
  calculateContainRenderArea,
  convertToDeviceCoords,
  resolveScreenSize,
} from './utils';

describe('远程桌面坐标换算', () => {
  it('会排除 contain 产生的上下留白', () => {
    const result = calculateContainRenderArea(1000, 1000, 1920, 1080, 500, 100);

    expect(result.renderedWidth).toBeCloseTo(1000);
    expect(result.renderedHeight).toBeCloseTo(562.5);
    expect(result.offsetY).toBeCloseTo(218.75);
    expect(result.isValidClick).toBe(false);
  });

  it('会把实际渲染区域边缘映射到设备边缘坐标', () => {
    const result = calculateContainRenderArea(
      1000,
      1000,
      1920,
      1080,
      999,
      781.25,
    );
    const coords = convertToDeviceCoords(
      result.adjustedX,
      result.adjustedY,
      result.renderedWidth,
      result.renderedHeight,
      1920,
      1080,
    );

    expect(result.isValidClick).toBe(true);
    expect(coords).toEqual({ x: 1918, y: 1079 });
  });
});

describe('转屏后坐标基准同步', () => {
  it('没有 meta 时坐标基准就是画面尺寸', () => {
    expect(
      resolveScreenSize(
        { width: 0, height: 0 },
        { width: 1080, height: 2400 },
        false,
      ),
    ).toEqual({ width: 1080, height: 2400 });
    // Android 转屏后每帧图片尺寸变了，基准跟着变
    expect(
      resolveScreenSize(
        { width: 1080, height: 2400 },
        { width: 2400, height: 1080 },
        false,
      ),
    ).toEqual({ width: 2400, height: 1080 });
  });

  it('有 meta 时基准保持真机分辨率，转屏后把宽高对调', () => {
    // 鸿蒙推流会降采样：画面尺寸不是真机尺寸，不能拿画面尺寸当基准
    const meta = { width: 1260, height: 2720 };
    expect(resolveScreenSize(meta, { width: 630, height: 1360 }, true)).toBe(
      meta,
    );
    // 设备转横屏：画面方向变了，基准对调成横向的真机分辨率
    expect(resolveScreenSize(meta, { width: 1360, height: 630 }, true)).toEqual(
      { width: 2720, height: 1260 },
    );
    // 转回竖屏
    expect(
      resolveScreenSize(
        { width: 2720, height: 1260 },
        { width: 630, height: 1360 },
        true,
      ),
    ).toEqual(meta);
  });

  it('画面尺寸还没出来时不动基准', () => {
    const current = { width: 1260, height: 2720 };
    expect(resolveScreenSize(current, { width: 0, height: 0 }, true)).toBe(
      current,
    );
  });
});
