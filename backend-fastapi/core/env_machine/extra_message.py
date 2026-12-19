#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-19
@File: extra_message.py
@Desc: 扩展信息（extra_message）中「标签 → 配置」的解析、校验与合并

标签配置有两种写法，可以混用：
    {"web_test": {...}}                       单标签独享一份配置
    {"window_a,window_b,window_c": {...}}     多标签共用一份配置（key 用逗号分隔标签）

顶层值不是对象的字段（如 Linux 设备的 account/password/port、device_model 等）
不属于标签配置，原样保留。本模块只做纯函数，不依赖 DB 和 Redis。
"""
import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional

# 与标签字段（mark）一致：支持英文逗号、中文逗号、顿号
_TAG_SEPARATOR = re.compile(r"[,，、]")
# 多标签共用一份配置时，key 里标签之间的分隔符
MERGE_TAG_SEPARATOR = ","


def split_tags(value: Optional[str]) -> list[str]:
    """拆分标签串（或配置 key），去掉空白项。"""
    return [tag.strip() for tag in _TAG_SEPARATOR.split(value or "") if tag.strip()]


def _unique(tags: list[str]) -> list[str]:
    """去重并保持原有顺序。"""
    return list(dict.fromkeys(tags))


def _config_signature(config: dict) -> str:
    """配置的归一化签名：键顺序不同、内容相同的配置视为同一份。"""
    return json.dumps(
        config, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )


def find_tag_entry(extra_message: Any, tag: str) -> tuple[bool, Any]:
    """按 key 顺序查找第一个包含该标签的条目，返回 (是否命中, 对应的值)。"""
    if not isinstance(extra_message, dict):
        return False, None
    for key, value in extra_message.items():
        if tag in split_tags(key):
            return True, value
    return False, None


def get_tag_config(extra_message: Any, tag: str) -> Optional[dict]:
    """取标签对应的配置对象；没有或不是对象时返回 None。"""
    found, value = find_tag_entry(extra_message, tag)
    return value if found and isinstance(value, dict) else None


def tag_config_error(extra_message: Any, tag: str) -> Optional[str]:
    """校验单个标签有非空的配置对象，返回错误信息；通过返回 None。"""
    found, value = find_tag_entry(extra_message, tag)
    if not found or not value:
        return f"标签 '{tag}' 在扩展信息中缺少对应配置"
    if not isinstance(value, dict):
        return f"标签 '{tag}' 的配置必须是对象格式"
    return None


def first_tag_config_error(extra_message: Any, mark: Optional[str]) -> Optional[str]:
    """按标签顺序校验每个标签都有配置对象，返回第一条错误信息；全部通过返回 None。"""
    for tag in split_tags(mark):
        error = tag_config_error(extra_message, tag)
        if error:
            return error
    return None


def tag_overlap_error(extra_message: Any) -> Optional[str]:
    """校验同一个标签只出现在一个配置 key 里，返回第一条错误信息；没有重叠返回 None。

    申请时按 key 顺序取第一个包含该标签的配置，同一个标签写在多个 key 里时，
    取到哪份取决于书写顺序，所以保存时就拦住。
    """
    if not isinstance(extra_message, dict):
        return None

    keys_by_tag: dict[str, list[str]] = {}
    for key, value in extra_message.items():
        if not isinstance(value, dict):
            continue
        # 同一个 key 里重复写的标签只算一次
        for tag in dict.fromkeys(split_tags(key)):
            keys_by_tag.setdefault(tag, []).append(key)

    for tag, keys in keys_by_tag.items():
        if len(keys) > 1:
            # 先拼好再放进 f-string：表达式里不能有反斜杠和嵌套的同类引号（容器的 Python 3.11 不支持）
            quoted_keys = ", ".join(f'"{key}"' for key in keys)
            return (
                f"标签 '{tag}' 同时出现在 {quoted_keys} 里，"
                f"同一标签只能保留一份配置：请删掉多余的，或把它们合并成一个用逗号分隔标签的 key"
            )
    return None


@dataclass
class MergeGroup:
    """合并后的一组配置：共用同一份配置的标签。"""
    tags: list[str] = field(default_factory=list)        # 合并后的标签，按出现顺序
    source_keys: list[str] = field(default_factory=list)  # 合并前的 key
    config: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        """合并后写入 extra_message 的 key。"""
        return MERGE_TAG_SEPARATOR.join(self.tags)


@dataclass
class MergeResult:
    merged: Optional[dict]            # 合并后的 extra_message；无需改动或有冲突时为 None
    groups: list[MergeGroup]          # 合并后的全部分组（含原本就是单标签的）
    conflicts: list[str] = field(default_factory=list)  # 同时出现在不同配置下的标签


def merge_tag_configs(extra_message: Any) -> MergeResult:
    """把配置完全相同的标签合并成一个逗号分隔的 key。

    - 分组按首次出现的顺序排列，组内标签按首次出现的顺序排列
    - 非对象字段保持原位不动
    - 同一标签出现在配置不同的多个 key 下时无法判断该用哪份，整条不合并（conflicts 记录这些标签）
    - 结果与原内容相同时返回 merged=None（重复执行是幂等的）
    """
    if not isinstance(extra_message, dict):
        return MergeResult(None, [])

    groups: list[MergeGroup] = []
    group_by_signature: dict[str, MergeGroup] = {}
    signature_by_tag: dict[str, str] = {}
    conflicts: list[str] = []

    for key, value in extra_message.items():
        tags = split_tags(key) if isinstance(value, dict) else []
        if not tags:
            continue
        signature = _config_signature(value)
        group = group_by_signature.get(signature)
        if group is None:
            group = MergeGroup(config=value)
            group_by_signature[signature] = group
            groups.append(group)
        group.source_keys.append(key)
        group.tags = _unique([*group.tags, *tags])
        for tag in tags:
            owner = signature_by_tag.setdefault(tag, signature)
            if owner != signature and tag not in conflicts:
                conflicts.append(tag)

    if conflicts:
        return MergeResult(None, groups, conflicts)

    merged: dict[str, Any] = {}
    emitted: set[str] = set()
    for key, value in extra_message.items():
        tags = split_tags(key) if isinstance(value, dict) else []
        if not tags:
            merged[key] = value
            continue
        signature = _config_signature(value)
        if signature in emitted:
            continue  # 同组的后续 key 并入首次出现的 key
        merged[group_by_signature[signature].key] = value
        emitted.add(signature)

    return MergeResult(None if merged == extra_message else merged, groups)
