import { describe, expect, it } from 'vitest';

import {
  formatCompareChange,
  formatDayLabel,
  formatExecuteTime,
  getCompareClass,
  getPassRateClass,
  todayStr,
} from './utils';

describe('formatExecuteTime', () => {
  it('formats to YYYY-MM-DD HH:mm', () => {
    expect(formatExecuteTime('2026-03-28T15:20:00')).toBe('2026-03-28 15:20');
  });
  it('returns -- for null', () => {
    expect(formatExecuteTime(null)).toBe('--');
  });
});

describe('formatDayLabel', () => {
  it('labels same business date as 今天', () => {
    expect(formatDayLabel('2026-03-29T03:30:00', '2026-03-29')).toBe(
      '今天 03:30',
    );
  });
  it('labels previous day as 昨天', () => {
    expect(formatDayLabel('2026-03-28T22:41:00', '2026-03-29')).toBe(
      '昨天 22:41',
    );
  });
  it('labels other days as MM-DD HH:mm', () => {
    expect(formatDayLabel('2026-03-26T10:00:00', '2026-03-29')).toBe(
      '03-26 10:00',
    );
  });
  it('returns -- for null', () => {
    expect(formatDayLabel(null, '2026-03-29')).toBe('--');
  });
});

describe('compare', () => {
  it('formats change', () => {
    expect(formatCompareChange(3)).toBe('↑3');
    expect(formatCompareChange(-5)).toBe('↓5');
    expect(formatCompareChange(0)).toBe('→0');
    expect(formatCompareChange(null)).toBe('--');
  });
  it('assigns classes', () => {
    expect(getCompareClass(3)).toBe('is-danger');
    expect(getCompareClass(-5)).toBe('is-success');
    expect(getCompareClass(0)).toBe('is-muted');
    expect(getCompareClass(null)).toBe('is-muted');
  });
});

describe('pass rate class', () => {
  it('success when >= 80', () => {
    expect(getPassRateClass('87.5%')).toBe('is-success');
    expect(getPassRateClass('80%')).toBe('is-success');
  });
  it('warning when < 80', () => {
    expect(getPassRateClass('63.2%')).toBe('is-warning');
  });
});

describe('todayStr', () => {
  it('returns YYYY-MM-DD', () => {
    expect(todayStr()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });
});
