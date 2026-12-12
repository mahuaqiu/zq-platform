import { describe, expect, it } from 'vitest';

import { buildExtraMessageGroups, formatExtraMessage } from './common';

describe('buildExtraMessageGroups', () => {
  it('turns each tag config into a titled group', () => {
    expect(
      buildExtraMessageGroups({
        web: { account: 'tester', name: '张三', password: '123456' },
        web_webrtc: { account: 'webrtc', name: '李四', password: 'abcdef' },
      }),
    ).toEqual([
      {
        title: 'web',
        fields: [
          { key: 'account', value: 'tester' },
          { key: 'name', value: '张三' },
          { key: 'password', value: '123456' },
        ],
      },
      {
        title: 'web_webrtc',
        fields: [
          { key: 'account', value: 'webrtc' },
          { key: 'name', value: '李四' },
          { key: 'password', value: 'abcdef' },
        ],
      },
    ]);
  });

  it('collects top-level plain fields into one leading untitled group', () => {
    // 顶层普通字段夹在分组中间时，仍统一放到最前面，位置不随字段顺序变化
    expect(
      buildExtraMessageGroups({
        CPU: 'Intel i7',
        web: { account: 'tester' },
        RAM: 16,
        virtualized: true,
      }),
    ).toEqual([
      {
        title: null,
        fields: [
          { key: 'CPU', value: 'Intel i7' },
          { key: 'RAM', value: '16' },
          { key: 'virtualized', value: 'true' },
        ],
      },
      { title: 'web', fields: [{ key: 'account', value: 'tester' }] },
    ]);
  });

  it('shows empty values as a dash and nested values as compact JSON', () => {
    expect(
      buildExtraMessageGroups({
        empty: null,
        blank: '',
        missing: undefined,
        tags: ['a', 'b'],
        nested: { deep: { value: 1 } },
      }),
    ).toEqual([
      {
        title: null,
        fields: [
          { key: 'empty', value: '-' },
          { key: 'blank', value: '-' },
          { key: 'missing', value: '-' },
          { key: 'tags', value: '["a","b"]' },
        ],
      },
      { title: 'nested', fields: [{ key: 'deep', value: '{"value":1}' }] },
    ]);
  });

  it('returns no groups when there is nothing to show', () => {
    expect(buildExtraMessageGroups({})).toEqual([]);
    expect(buildExtraMessageGroups(null)).toEqual([]);
    expect(buildExtraMessageGroups(undefined)).toEqual([]);
    // 非对象（历史脏数据）与数组不拆分，调用方退回只展示单元格文本
    expect(
      buildExtraMessageGroups('text' as unknown as Record<string, any>),
    ).toEqual([]);
    expect(
      buildExtraMessageGroups([1, 2] as unknown as Record<string, any>),
    ).toEqual([]);
  });

  it('keeps a tag with an empty config as a titled group without fields', () => {
    expect(buildExtraMessageGroups({ web: {} })).toEqual([
      { title: 'web', fields: [] },
    ]);
  });
});

describe('formatExtraMessage', () => {
  it('keeps the cell text unchanged for grouped tag configs', () => {
    // 单元格仍显示原有文案，分组只影响悬浮提示
    const extra = { web: { account: 'tester', name: '张三', password: '1' } };
    expect(formatExtraMessage(extra)).toBe(JSON.stringify(extra));
  });
});
