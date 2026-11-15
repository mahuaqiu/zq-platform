# tests/test_action_atom_yaml.py
"""AW YAML 解析校验：合法解析 / code 重复 / 分组未定义 / 缺 actions / params 归一化。"""
import pytest

from core.scenario.atom_yaml import parse_aw_yaml

VALID = """
version: 1
groups:
  - {key: click, label: 点击}
  - {key: verify, label: 验证}
actions:
  - code: ocr_click
    name: 点击OCR文字
    category: click
    params:
      - {key: target, label: 目标文字, type: string, required: true}
      - {key: match_mode, label: 匹配模式, type: enum, options: [exact, contains]}
  - code: ocr_assert
    category: verify
    verify: true
"""


def test_parse_valid_defaults():
    d = parse_aw_yaml(VALID)
    assert [g["key"] for g in d["groups"]] == ["click", "verify"]
    a0, a1 = d["actions"]
    assert a0["name"] == "点击OCR文字"
    assert a0["verify"] is False and a0["description"] is None
    assert a0["params"][0] == {"key": "target", "label": "目标文字", "type": "string", "required": True, "options": None}
    assert a0["params"][1]["options"] == ["exact", "contains"]
    # name 缺省用 code；verify 缺省 False
    assert a1["name"] == "ocr_assert" and a1["verify"] is True and a1["params"] == []


def test_parse_duplicate_code_rejected():
    bad = VALID + "  - code: ocr_click\n    category: click\n"
    with pytest.raises(ValueError, match="ocr_click"):
        parse_aw_yaml(bad)


def test_parse_category_not_in_groups_rejected():
    bad = VALID.replace("category: verify", "category: nope")
    with pytest.raises(ValueError, match="nope"):
        parse_aw_yaml(bad)


def test_parse_missing_actions_rejected():
    with pytest.raises(ValueError, match="actions"):
        parse_aw_yaml("version: 1\ngroups:\n  - {key: click, label: 点击}\n")


def test_parse_bad_yaml_rejected():
    with pytest.raises(ValueError, match="YAML"):
        parse_aw_yaml("groups: [unclosed")


def test_parse_bad_param_type_rejected():
    bad = VALID.replace("type: string", "type: text")
    with pytest.raises(ValueError, match="target"):
        parse_aw_yaml(bad)
