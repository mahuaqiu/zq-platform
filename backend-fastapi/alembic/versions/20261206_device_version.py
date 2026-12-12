"""add device_version to env_machine

Revision ID: 20261206_device_version
Revises: c3e5a7f9b1d2
Create Date: 2026-12-06

设备系统版本号由 Worker 启动时查询一次后随注册上报，区别于已有的
version（Worker 软件版本）。

原先接在合并迁移 d7a8e9f0b1c2 之后；场景回放（20261115_*）连同该合并点
已随合并 6f1a0d5 的回退移除，这里改接测试报告链的头。库里已记录的本版本号不变。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20261206_device_version'
down_revision: Union[str, None] = 'c3e5a7f9b1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'env_machine',
        sa.Column('device_version', sa.String(length=64), nullable=True, comment='设备系统版本')
    )


def downgrade() -> None:
    op.drop_column('env_machine', 'device_version')
