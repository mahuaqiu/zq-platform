"""scenario_step (scenario_id, seq) 唯一索引

并发 steps/batch / insert-snapshot / save 在行锁串行化下不会产生重复 seq；
唯一索引作为数据库层兜底，防止未来新写入路径绕过行锁静默写重（重复 seq
会破坏全局顺序并导致导出 zip 成员名互撞）。

Revision ID: 20261115_scnseq
"""
from alembic import op
import sqlalchemy as sa

revision = "20261115_scnseq"
down_revision = "20261115_scenario"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index("ix_scenario_step_scenario_seq", table_name="scenario_step")
    op.create_index(
        "ix_scenario_step_scenario_seq",
        "scenario_step",
        ["scenario_id", "seq"],
        unique=True,
    )


def downgrade():
    op.drop_index("ix_scenario_step_scenario_seq", table_name="scenario_step")
    op.create_index("ix_scenario_step_scenario_seq", "scenario_step", ["scenario_id", "seq"])
