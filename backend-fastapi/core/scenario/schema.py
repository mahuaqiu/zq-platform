# core/scenario/schema.py
"""场景回放请求/响应模型（Pydantic v2）。"""
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ScenarioUserConfig(BaseModel):
    user: str = Field(..., description="用户占位 A/B/C")
    tag: str = Field(..., description="申请标签，如 web/windows")


class ScenarioCreateRequest(BaseModel):
    name: str = Field(..., max_length=100)
    description: Optional[str] = None
    namespace: str = Field(..., description="设备池 namespace")
    users_config: list[ScenarioUserConfig] = Field(..., min_length=1)


class StepIn(BaseModel):
    """步骤入参（保存全量替换 / worker 回传共用）。"""
    id: Optional[str] = Field(None, description="已有步骤ID；编辑器保存传入以保留截图，未命中视为新增")
    user: str
    source: str = Field(default="recorded", description="recorded|manual|verify")
    action_type: str
    action_params: dict[str, Any] = Field(default_factory=dict)
    screenshot_b64: Optional[str] = Field(None, description="操作前截图 base64(JPEG)；保存接口可不传")
    extra_shots_b64: Optional[list[dict[str, str]]] = Field(
        None, description='多设备快照 [{"user":"B","b64":"..."}]'
    )
    enabled: bool = True
    note: Optional[str] = None


class ScenarioSaveRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    steps: Optional[list[StepIn]] = None  # 传了则全量替换


class StepOut(BaseModel):
    id: str
    seq: int
    user: str
    source: str
    action_type: str
    action_params: dict[str, Any]
    screenshot_url: Optional[str] = None
    extra_shots: Optional[list[dict[str, str]]] = None
    enabled: bool
    note: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class ScenarioListItem(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    namespace: str
    users_config: list[ScenarioUserConfig]
    status: str
    step_count: int = 0
    sys_create_datetime: Optional[str] = None
    sys_update_datetime: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class ScenarioDetailResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    namespace: str
    users_config: list[ScenarioUserConfig]
    status: str
    machines: Optional[dict[str, Any]] = None
    steps: list[StepOut]


class RecordStartResponse(BaseModel):
    recording_session_id: str
    machines: dict[str, Any]


class KeepaliveResponse(BaseModel):
    expired: bool = False
    remaining_seconds: int = 0


class RecordStopRequest(BaseModel):
    release: bool = True


class AtomImportRequest(BaseModel):
    yaml_text: str = Field(..., min_length=1, description="AW YAML 文本")


class AtomUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=50)
    enabled: Optional[bool] = None
    description: Optional[str] = None


class AtomMoveRequest(BaseModel):
    dir: int = Field(..., description="-1 上移 / 1 下移")
