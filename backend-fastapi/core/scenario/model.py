# core/scenario/model.py
"""场景回放模型：场景 / 步骤 / 截图。"""
from sqlalchemy import Column, String, Text, Integer, JSON, Boolean, DateTime, Index

from app.base_model import BaseModel


class ScenarioScenario(BaseModel):
    """录制场景。status: draft(录制中)|saved(已保存)；放弃=软删。"""
    __tablename__ = "scenario_scenario"

    name = Column(String(100), nullable=False, comment="场景名称")
    description = Column(Text, nullable=True, comment="场景描述")
    namespace = Column(String(50), nullable=False, comment="设备池 namespace")
    users_config = Column(JSON, nullable=False, comment='用户配置 [{"user":"A","tag":"web"}]')
    machines = Column(JSON, nullable=True, comment="录制占用设备 {user:{id,ip,port,device_sn,device_type}}")
    status = Column(String(20), nullable=False, default="draft", index=True, comment="draft|saved")
    recording_session_id = Column(String(50), nullable=True, comment="录制会话ID(=nanoid)")
    recording_started_at = Column(DateTime, nullable=True, comment="录制开始时间")

    __table_args__ = (
        Index("ix_scenario_status", "status"),
        Index("ix_scenario_create", "sys_create_datetime"),
    )


class ScenarioStep(BaseModel):
    """场景步骤（seq 为全局顺序，含跨用户交错）。"""
    __tablename__ = "scenario_step"

    scenario_id = Column(String(50), nullable=False, index=True)
    seq = Column(Integer, nullable=False, comment="全局顺序号")
    user = Column(String(10), nullable=False, comment="归属用户 A/B/C")
    source = Column(String(20), nullable=False, default="recorded", comment="recorded|manual|verify")
    action_type = Column(String(40), nullable=False, comment="动作类型(对齐 worker action_type)")
    action_params = Column(JSON, nullable=False, default=dict, comment="动作参数(对齐 worker Action)")
    screenshot_id = Column(String(50), nullable=True, comment="操作前截图ID")
    extra_shots = Column(JSON, nullable=True, comment='插入步骤多设备截图 [{"user":"B","shot_id":"..."}]')
    enabled = Column(Boolean, nullable=False, default=True, comment="启用(禁用步导出时跳过)")
    note = Column(Text, nullable=True, comment="备注")

    __table_args__ = (
        Index("ix_scenario_step_scenario_seq", "scenario_id", "seq"),
    )


class ScenarioScreenshot(BaseModel):
    """操作前截图（本地盘存储）。"""
    __tablename__ = "scenario_screenshot"

    scenario_id = Column(String(50), nullable=False, index=True)
    file_path = Column(String(255), nullable=False, comment="相对 settings.SCENARIO_SCREENSHOT_PATH 的路径")
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    ocr_result = Column(JSON, nullable=True, comment="懒加载 OCR 结果 [{text,bbox,center}]")


class ScenarioActionAtom(BaseModel):
    """原子方法（AW）清单：YAML 导入为唯一批量写入口。

    category 对应导入 YAML 的 groups[].key；category_label/group_order 冗余组定义，
    展示顺序 = group_order → 组内 sort。verify=true 的方法拖到卡片上转 verify 步骤。
    """
    __tablename__ = "scenario_action_atom"

    code = Column(String(50), nullable=False, comment="与 worker action_type 对齐")
    name = Column(String(50), nullable=False, comment="中文名")
    category = Column(String(30), nullable=False, comment="分组 key")
    category_label = Column(String(30), nullable=False, default="", comment="分组显示名(导入冗余)")
    group_order = Column(Integer, nullable=False, default=99, comment="分组展示顺序")
    verify = Column(Boolean, nullable=False, default=False, comment="验证类(拖到卡片转 verify)")
    description = Column(Text, nullable=True, comment="一句话描述")
    params_schema = Column(JSON, nullable=True, comment="参数定义 [{key,label,type,required,options}]")
    enabled = Column(Boolean, nullable=False, default=True, comment="启用(面板/弹窗过滤)")
    source = Column(String(10), nullable=False, default="import", comment="import|manual")

    __table_args__ = (
        Index("ux_action_atom_code", "code", unique=True),
        Index("ix_action_atom_cat", "category", "sort"),
    )
