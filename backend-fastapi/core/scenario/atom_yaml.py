# core/scenario/atom_yaml.py
"""AW YAML 解析与校验（原子方法导入的唯一入口格式）。"""
import yaml

PARAM_TYPES = {"string", "int", "number", "bool", "enum"}


def parse_aw_yaml(text: str) -> dict:
    """解析并校验 AW YAML；失败抛 ValueError（消息含 code/原因，多条以「；」连接）。

    返回 {"groups": [{"key","label"}], "actions": [{"code","name","category",
    "verify","description","params"}]}；params 归一化为
    {"key","label","type","required","options"}（options 仅 enum 有）。
    """
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML 语法错误: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("YAML 顶层必须是映射")
    actions = data.get("actions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("缺少 actions 列表或为空")

    errors: list[str] = []
    groups = []
    for g in (data.get("groups") or []):
        if isinstance(g, dict) and g.get("key"):
            groups.append({"key": str(g["key"]), "label": str(g.get("label") or g["key"])})
    gkeys = {g["key"] for g in groups}

    parsed = []
    seen: set[str] = set()
    for raw in actions:
        if not isinstance(raw, dict) or not raw.get("code"):
            errors.append("actions 存在缺 code 的项")
            continue
        code = str(raw["code"])
        ctx = f"[{code}]"
        if code in seen:
            errors.append(f"{ctx} code 重复")
            continue
        seen.add(code)
        category = str(raw.get("category") or "")
        if category not in gkeys:
            errors.append(f"{ctx} category '{category}' 未在 groups 中定义")
        params = []
        for p in (raw.get("params") or []):
            if not isinstance(p, dict) or not p.get("key"):
                errors.append(f"{ctx} params 存在缺 key 的项")
                continue
            ptype = str(p.get("type") or "string")
            if ptype not in PARAM_TYPES:
                errors.append(f"{ctx} 参数 {p['key']} type '{ptype}' 不合法(可选: {sorted(PARAM_TYPES)})")
                continue
            params.append({
                "key": str(p["key"]), "label": str(p.get("label") or p["key"]),
                "type": ptype, "required": bool(p.get("required")),
                "options": [str(o) for o in p.get("options")] if ptype == "enum" else None,
            })
        parsed.append({
            "code": code,
            "name": str(raw.get("name") or code),
            "category": category,
            "verify": bool(raw.get("verify")),
            "description": str(raw["description"]) if raw.get("description") else None,
            "params": params,
        })
    if errors:
        raise ValueError("；".join(errors))
    return {"groups": groups, "actions": parsed}
