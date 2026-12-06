"""scenario_action_atom: 原子方法表 + 18 类型种子

Revision ID: 20261115_scnatom
"""
from alembic import op
import sqlalchemy as sa

revision = "20261115_scnatom"
down_revision = "20261115_scnseq"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scenario_action_atom",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("category_label", sa.String(30), nullable=False, server_default=""),
        sa.Column("group_order", sa.Integer(), nullable=False, server_default="99"),
        sa.Column("verify", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("params_schema", sa.JSON(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("source", sa.String(10), nullable=False, server_default="import"),
        sa.Column("sort", sa.Integer(), server_default="0"),
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("sys_create_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_update_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_creator_id", sa.String(50), nullable=True),
        sa.Column("sys_modifier_id", sa.String(50), nullable=True),
    )
    op.create_index("ux_action_atom_code", "scenario_action_atom", ["code"], unique=True)
    op.create_index("ix_action_atom_cat", "scenario_action_atom", ["category", "sort"])
    _seed()


def _seed():
    table = sa.Table(
        "scenario_action_atom",
        sa.MetaData(),
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("code", sa.String(50)),
        sa.Column("name", sa.String(50)),
        sa.Column("category", sa.String(30)),
        sa.Column("category_label", sa.String(30)),
        sa.Column("group_order", sa.Integer()),
        sa.Column("verify", sa.Boolean()),
        sa.Column("description", sa.Text()),
        sa.Column("params_schema", sa.JSON()),
        sa.Column("enabled", sa.Boolean()),
        sa.Column("source", sa.String(10)),
        sa.Column("sort", sa.Integer()),
        sa.Column("is_deleted", sa.Boolean()),
    )

    def P(key, label, type_, req=False, opts=None):
        return {"key": key, "label": label, "type": type_, "required": req, "options": opts}

    # code, name, category, label, gorder, sort, verify, desc, params
    SEED = [
        ("ocr_click", "点击OCR文字", "click", "点击", 1, 1, False, "OCR 识别并点击命中的文字",
         [P("target", "目标文字", "string", True), P("match_mode", "匹配模式", "enum", False, ["exact", "contains", "regex"]), P("timeout", "超时(ms)", "int")]),
        ("image_click", "点击图片", "click", "点击", 1, 2, False, "图像模板匹配并点击",
         [P("tpl", "模板图片", "string", True), P("threshold", "匹配阈值(0-1)", "number")]),
        ("click", "点击坐标", "click", "点击", 1, 3, False, "按坐标点击",
         [P("x", "X 坐标", "int", True), P("y", "Y 坐标", "int", True)]),
        ("ocr_input", "OCR输入", "input", "输入", 2, 1, False, "OCR 定位标签后输入内容",
         [P("target", "定位文字标签", "string", True), P("value", "输入内容", "string", True)]),
        ("input", "坐标输入", "input", "输入", 2, 2, False, "先点击指定坐标再输入文本",
         [P("value", "输入内容", "string", True)]),
        ("paste", "粘贴文本", "input", "输入", 2, 3, False, "剪贴板 Ctrl+V 粘贴",
         [P("value", "粘贴内容", "string", True)]),
        ("swipe", "滑动", "gesture", "手势 / 按键", 3, 1, False, "从起点滑动到终点",
         [P("from_x", "起点 X", "int", True), P("from_y", "起点 Y", "int", True), P("to_x", "终点 X", "int", True), P("to_y", "终点 Y", "int", True)]),
        ("scroll", "滚轮滚动", "gesture", "手势 / 按键", 3, 2, False, "滚轮滚动，正下负上",
         [P("x", "滚动位置 X", "int", True), P("y", "滚动位置 Y", "int", True), P("value", "齿格数(正下负上，默认3)", "int")]),
        ("press", "按键", "gesture", "手势 / 按键", 3, 3, False, "按键操作（Enter/Escape…）",
         [P("value", "键名", "string", True)]),
        ("ocr_wait", "等待文字出现", "verify", "验证", 4, 1, True, "等待目标文字出现",
         [P("target", "目标文字", "string", True), P("timeout", "超时(ms，默认5000)", "int")]),
        ("ocr_assert", "断言文字", "verify", "验证", 4, 2, True, "断言文字存在/不存在",
         [P("target", "目标文字", "string", True), P("negate", "断言不存在", "bool")]),
        ("image_assert", "断言图片", "verify", "验证", 4, 3, True, "断言模板图像存在/不存在",
         [P("tpl", "模板图片", "string", True)]),
        ("ocr_exist", "文字存在检查", "verify", "验证", 4, 4, True, "检查文字是否存在",
         [P("target", "目标文字", "string", True)]),
        ("start_app", "拉起APP", "system", "应用 / 系统", 5, 1, False, "启动应用",
         [P("value", "应用标识", "string", True)]),
        ("stop_app", "停止APP", "system", "应用 / 系统", 5, 2, False, "关闭应用",
         [P("value", "应用标识", "string", True)]),
        ("cmd_exec", "命令行", "system", "应用 / 系统", 5, 3, False, "宿主机执行命令（@tools/ 占位符保留）",
         [P("value", "命令", "string", True), P("background", "后台执行", "bool")]),
        ("navigate", "打开网页", "system", "应用 / 系统", 5, 4, False, "导航到 URL（Web 专用）",
         [P("value", "URL", "string", True)]),
        ("wait", "等待", "system", "应用 / 系统", 5, 5, False, "固定等待",
         [P("value", "等待时长(ms)", "int", True)]),
    ]

    from app.base_model import generate_nanoid
    rows = [
        {
            "id": generate_nanoid(), "code": code, "name": name, "category": cat,
            "category_label": label, "group_order": gorder, "verify": verify,
            "description": desc, "params_schema": params, "enabled": True,
            "source": "import", "sort": sort, "is_deleted": False,
        }
        for (code, name, cat, label, gorder, sort, verify, desc, params) in SEED
    ]
    op.bulk_insert(table, rows)


def downgrade():
    op.drop_index("ix_action_atom_cat", table_name="scenario_action_atom")
    op.drop_index("ux_action_atom_code", table_name="scenario_action_atom")
    op.drop_table("scenario_action_atom")
