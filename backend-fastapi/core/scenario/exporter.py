# core/scenario/exporter.py
"""导出：Markdown 固定模板 + zip(md + screenshots/)。"""
import io
import zipfile
from datetime import datetime

TYPE_NAMES = {
    "ocr_click": "点击OCR文字", "ocr_input": "OCR输入", "input": "直接输入",
    "paste": "粘贴", "image_click": "点击图片", "click": "点击坐标",
    "swipe": "滑动", "scroll": "滚动", "press": "按键",
    "ocr_wait": "等待文字出现", "ocr_assert": "断言文字",
    "image_assert": "断言图片", "ocr_exist": "文字存在检查",
    "start_app": "拉起APP", "stop_app": "停止APP",
    "cmd_exec": "命令行", "navigate": "打开网页", "wait": "等待",
    "screenshot": "手动截图", "verify": "验证点", "note": "备注",
}


def render_markdown(scn: dict, steps: list[dict], type_names: dict | None = None) -> str:
    """渲染导出 md。type_names 为原子方法库的 code→中文名（导入联动），缺失回退内置映射。"""
    names = {**TYPE_NAMES, **(type_names or {})}
    enabled = [s for s in steps if s.get("enabled")]
    disabled_count = len(steps) - len(enabled)
    users = ", ".join(f"user{u['user']}={u['tag']}" for u in scn.get("users_config", []))
    # 优先用调用方注入的 _tag_by_user，缺省时从 users_config 推导
    tag_by_user = scn.get("_tag_by_user") or {u["user"]: u["tag"] for u in scn.get("users_config", [])}
    verify_count = sum(1 for s in enabled if s["action_type"] == "verify")
    lines = [
        f"# 场景：{scn['name']}",
        f"- 设备池: {scn['namespace']}",
        f"- 用户: {users}",
        f"- 步骤: {len(steps)}（启用 {len(enabled)}，已禁用 {disabled_count} 不导出）",
        f"- 验证点: {verify_count}",
        f"- 导出时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    for s in enabled:
        params = s.get("action_params") or {}
        type_name = names.get(s["action_type"], s["action_type"])
        src = "（手动插入）" if s.get("source") == "manual" else ""
        lines.append("")
        lines.append(f"## STEP {s['seq']} [user{s['user']}·{tag_by_user.get(s['user'], '')}] {type_name}{src}")
        lines.append(f"- 动作: {s['action_type']}")
        if params.get("target"):
            lines.append(f"- 目标文字: {params['target']}")
        if params.get("value"):
            lines.append(f"- {'命令' if s['action_type'] == 'cmd_exec' else '输入内容'}: {params['value']}")
        if params.get("match_mode"):
            # 导出契约冻结：params 含 match_mode 时渲染匹配行，超时内联（避免与独立超时行重复）
            match_line = f"- 匹配: {params['match_mode']}"
            if params.get("timeout"):
                match_line += f" · 超时 {params['timeout']}ms"
            lines.append(match_line)
        elif params.get("timeout"):
            lines.append(f"- 超时: {params['timeout']}ms")
        if s.get("screenshot_url"):
            # 导出契约冻结：截图为 JPEG 字节，md 引用与 zip 成员统一 screenshots/step{seq}.jpg
            lines.append(f"- 截图: screenshots/step{s['seq']}.jpg")
        if s["action_type"] == "verify":
            lines.append(
                f"- 验证点: {params.get('sub', '')}「{params.get('target', '')}」{params.get('timeout', '')}s"
            )
        if s["action_type"] == "note":
            # note 类型步骤：params.text 即步骤内容，渲染为备注行；
            # 若同时携带 note 字段只渲染 params.text 一行（避免重复 `- 备注:`）
            lines.append(f"- 备注: {params.get('text', '')}")
        elif s.get("note"):
            lines.append(f"- 备注: {s['note']}")
    return "\n".join(lines) + "\n"


def build_zip(md_text: str, files: dict[str, bytes], md_name: str) -> bytes:
    """打包导出 zip（契约 §6：md 成员名为 {场景名}.md，SKILL 解析约定）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(md_name, md_text)
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()
