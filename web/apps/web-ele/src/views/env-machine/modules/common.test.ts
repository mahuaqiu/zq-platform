import { describe, expect, it } from 'vitest';

import {
  buildExtraMessageGroups,
  buildTagConflictMessage,
  findTagConfigConflicts,
  formatExtraMessage,
  getMissingExtraMessageTags,
  getTagColor,
  getTagConfig,
  getTagConfigEntries,
  mergeExtraMessage,
} from './common';

const ACCOUNT = { account: 'tester', password: 'secret' };
const OTHER = { account: 'webrtc', password: 'another' };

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
        tags: ['web'],
        fields: [
          { key: 'account', value: 'tester' },
          { key: 'name', value: '张三' },
          { key: 'password', value: '123456' },
        ],
      },
      {
        title: 'web_webrtc',
        tags: ['web_webrtc'],
        fields: [
          { key: 'account', value: 'webrtc' },
          { key: 'name', value: '李四' },
          { key: 'password', value: 'abcdef' },
        ],
      },
    ]);
  });

  it('lists every tag of a shared config key in the group title', () => {
    // 多个标签共用一份配置：key 是逗号分隔的标签，分组标题带上全部标签
    expect(
      buildExtraMessageGroups({ 'window_a, window_b，window_c': ACCOUNT }),
    ).toEqual([
      {
        title: 'window_a, window_b，window_c',
        tags: ['window_a', 'window_b', 'window_c'],
        fields: [
          { key: 'account', value: 'tester' },
          { key: 'password', value: 'secret' },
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
        tags: [],
        fields: [
          { key: 'CPU', value: 'Intel i7' },
          { key: 'RAM', value: '16' },
          { key: 'virtualized', value: 'true' },
        ],
      },
      {
        title: 'web',
        tags: ['web'],
        fields: [{ key: 'account', value: 'tester' }],
      },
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
        tags: [],
        fields: [
          { key: 'empty', value: '-' },
          { key: 'blank', value: '-' },
          { key: 'missing', value: '-' },
          { key: 'tags', value: '["a","b"]' },
        ],
      },
      {
        title: 'nested',
        tags: ['nested'],
        fields: [{ key: 'deep', value: '{"value":1}' }],
      },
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
      { title: 'web', tags: ['web'], fields: [] },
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

describe('getTagConfigEntries / getTagConfig', () => {
  it('reads a config shared by several tags from a comma separated key', () => {
    const extra = {
      'window_a,window_b,window_c': ACCOUNT,
      web_test: OTHER,
      device_model: 'ThinkPad',
    };
    expect(getTagConfigEntries(extra).map((entry) => entry.tags)).toEqual([
      ['window_a', 'window_b', 'window_c'],
      ['web_test'],
    ]);
    for (const tag of ['window_a', 'window_b', 'window_c']) {
      expect(getTagConfig(extra, tag)).toEqual(ACCOUNT);
    }
    expect(getTagConfig(extra, 'web_test')).toEqual(OTHER);
  });

  it('ignores top-level plain fields and empty keys', () => {
    const extra = { account: 'root', port: 22, '': ACCOUNT, ' , ': ACCOUNT };
    expect(getTagConfigEntries(extra)).toEqual([]);
    expect(getTagConfig(extra, 'account')).toBeNull();
  });

  it('returns null when the tag has no config or the value is not an object', () => {
    expect(getTagConfig({ window_a: ACCOUNT }, 'window_b')).toBeNull();
    expect(getTagConfig({ window_a: 'text' }, 'window_a')).toBeNull();
    expect(getTagConfig(null, 'window_a')).toBeNull();
    expect(getTagConfig(undefined, 'window_a')).toBeNull();
  });

  it('uses the first key that contains the tag when a tag is listed twice', () => {
    expect(getTagConfig({ 'a,b': ACCOUNT, b: OTHER }, 'b')).toEqual(ACCOUNT);
  });
});

describe('getMissingExtraMessageTags', () => {
  it('accepts tags covered by a shared config key', () => {
    const raw = JSON.stringify({ 'window_a,window_b,window_c': ACCOUNT });
    expect(
      getMissingExtraMessageTags(raw, 'window_c,window_a,window_b'),
    ).toEqual([]);
  });

  it('reports tags without any config', () => {
    const raw = JSON.stringify({ 'window_a,window_b': ACCOUNT });
    expect(
      getMissingExtraMessageTags(raw, 'window_a,window_c，window_d'),
    ).toEqual(['window_c', 'window_d']);
  });

  it('treats a non-object config as missing', () => {
    expect(getMissingExtraMessageTags('{"web": "text"}', 'web')).toEqual([
      'web',
    ]);
    expect(getMissingExtraMessageTags('{"web": null}', 'web')).toEqual(['web']);
  });

  it('treats every tag as missing when the JSON is invalid', () => {
    expect(getMissingExtraMessageTags('{oops', 'a,b')).toEqual(['a', 'b']);
  });
});

describe('mergeExtraMessage', () => {
  it('merges tags that have identical configs, keeping first-seen order', () => {
    const result = mergeExtraMessage({
      window_b: ACCOUNT,
      web_test: OTHER,
      window_a: ACCOUNT,
      window_c: ACCOUNT,
    });
    expect(result.conflicts).toEqual([]);
    expect(result.merged).toEqual({
      'window_b,window_a,window_c': ACCOUNT,
      web_test: OTHER,
    });
    expect(result.mergedGroups).toEqual([
      {
        from: ['window_b', 'window_a', 'window_c'],
        key: 'window_b,window_a,window_c',
      },
    ]);
  });

  it('ignores key order inside the config', () => {
    expect(
      mergeExtraMessage({
        a: { account: 'tester', password: 'secret' },
        b: { password: 'secret', account: 'tester' },
      }).merged,
    ).toEqual({ 'a,b': { account: 'tester', password: 'secret' } });
  });

  it('keeps plain top-level fields in place', () => {
    expect(
      mergeExtraMessage({ account: 'root', a: ACCOUNT, port: 22, b: ACCOUNT })
        .merged,
    ).toEqual({ account: 'root', 'a,b': ACCOUNT, port: 22 });
  });

  it('normalizes separators and duplicate tags', () => {
    expect(
      mergeExtraMessage({ 'a，b': ACCOUNT, b: ACCOUNT, 'c、a': ACCOUNT })
        .merged,
    ).toEqual({ 'a,b,c': ACCOUNT });
  });

  it('does not merge different configs', () => {
    const result = mergeExtraMessage({ a: ACCOUNT, b: OTHER });
    expect(result.merged).toBeNull();
    expect(result.mergedGroups).toEqual([]);
  });

  it('refuses to merge when a tag appears under two different configs', () => {
    const result = mergeExtraMessage({ 'a,b': ACCOUNT, b: OTHER, c: ACCOUNT });
    expect(result.merged).toBeNull();
    expect(result.conflicts).toEqual(['b']);
  });

  it('is idempotent', () => {
    const first = mergeExtraMessage({ a: ACCOUNT, b: ACCOUNT, web: OTHER });
    expect(mergeExtraMessage(first.merged).merged).toBeNull();
  });

  it('handles empty and invalid input', () => {
    expect(mergeExtraMessage({}).merged).toBeNull();
    expect(mergeExtraMessage(null).merged).toBeNull();
    expect(mergeExtraMessage(undefined).conflicts).toEqual([]);
  });
});

describe('findTagConfigConflicts / buildTagConflictMessage', () => {
  it('passes when every tag appears in a single key', () => {
    expect(
      findTagConfigConflicts({
        'windows_a,windows_b': ACCOUNT,
        web_test: OTHER,
      }),
    ).toEqual([]);
    expect(findTagConfigConflicts(null)).toEqual([]);
    expect(findTagConfigConflicts(undefined)).toEqual([]);
  });

  it('reports a tag listed in two keys with both keys', () => {
    expect(
      findTagConfigConflicts({
        'windows_a,windows_b': ACCOUNT,
        windows_b: OTHER,
      }),
    ).toEqual([
      { tag: 'windows_b', keys: ['windows_a,windows_b', 'windows_b'] },
    ]);
  });

  it('reports every duplicated tag, even when the configs are identical', () => {
    expect(
      findTagConfigConflicts({
        'windows_a,windows_b': ACCOUNT,
        'windows_b,windows_a': ACCOUNT,
      }),
    ).toEqual([
      {
        tag: 'windows_a',
        keys: ['windows_a,windows_b', 'windows_b,windows_a'],
      },
      {
        tag: 'windows_b',
        keys: ['windows_a,windows_b', 'windows_b,windows_a'],
      },
    ]);
  });

  it('ignores plain fields and a tag repeated inside one key', () => {
    expect(
      findTagConfigConflicts({
        account: 'root',
        'windows_a,windows_a': ACCOUNT,
        port: 22,
      }),
    ).toEqual([]);
  });

  it('builds a message naming the tag and its keys', () => {
    const conflicts = findTagConfigConflicts({
      'windows_a,windows_b': ACCOUNT,
      windows_b: OTHER,
    });
    expect(buildTagConflictMessage(conflicts)).toBe(
      '标签 windows_b 同时出现在 "windows_a,windows_b"、"windows_b" 里，同一标签只能保留一份配置',
    );
  });

  it('returns an empty message when there is no conflict', () => {
    expect(buildTagConflictMessage([])).toBe('');
  });

  it('mentions how many other tags are duplicated', () => {
    const conflicts = findTagConfigConflicts({
      'windows_a,windows_b': ACCOUNT,
      'windows_b,windows_a': ACCOUNT,
    });
    expect(buildTagConflictMessage(conflicts)).toBe(
      '标签 windows_a 同时出现在 "windows_a,windows_b"、"windows_b,windows_a" 里，同一标签只能保留一份配置（另有 1 个标签同样重复）',
    );
  });
});

describe('getTagColor', () => {
  it('colors tags by their platform prefix', () => {
    expect(getTagColor('windows_a')).toEqual(getTagColor('windows_test1'));
    expect(getTagColor('web_test').fg).not.toBe(getTagColor('windows_a').fg);
    expect(getTagColor('harmony_mobile_x').fg).toBe(
      getTagColor('harmony_pc_y').fg,
    );
    // 裸前缀本身也是合法标签
    expect(getTagColor('api')).toEqual(getTagColor('api_test'));
  });

  it('falls back to a neutral color for unknown prefixes', () => {
    expect(getTagColor('window_a')).toEqual(getTagColor('whatever'));
    expect(getTagColor('windowsa')).toEqual(getTagColor('whatever'));
  });
});
