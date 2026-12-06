"""merge test report summary refresh and scenario action atom heads

Revision ID: d7a8e9f0b1c2
Revises: c3e5a7f9b1d2, 20261115_scnatom
Create Date: 2026-12-06

测试报告汇总重做（c3e5a7f9b1d2）与场景回放（20261115_scenario → … → 20261115_scnatom）
分别从 b2d4e6f8a0c1 向后延伸，这里把两条链合成一个头；本身不改表结构。
"""
from typing import Sequence, Union

revision: str = "d7a8e9f0b1c2"
down_revision: Union[str, tuple[str, str], None] = (
    "c3e5a7f9b1d2",
    "20261115_scnatom",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
