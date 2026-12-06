"""test report summary refresh: file-level upload log, summary refresh columns

Revision ID: c3e5a7f9b1d2
Revises: b2d4e6f8a0c1
Create Date: 2026-12-06

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3e5a7f9b1d2'
down_revision: Union[str, None] = 'b2d4e6f8a0c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 上传日志：一行 = 一个 HTML 文件 = 一条用例的一次执行。
    # 旧唯一键（任务 + 轮次 + block）比新的严，存量数据一定满足新的唯一键
    op.drop_index('idx_task_round_block', table_name='test_report_upload_log')
    op.create_index(
        'idx_task_round_block_file', 'test_report_upload_log',
        ['task_project_id', 'round', 'testcase_block_id', 'file_name'], unique=True,
    )
    op.add_column(
        'test_report_upload_log',
        sa.Column('task_name', sa.String(length=100), nullable=True, comment='任务名称（上报时可选携带）'),
    )
    # 清理任务按上传时间删除上传日志
    op.create_index(
        op.f('ix_test_report_upload_log_upload_time'), 'test_report_upload_log',
        ['upload_time'], unique=False,
    )

    # 汇总：读时校验与冻结
    op.add_column(
        'test_report_summary',
        sa.Column('last_event_time', sa.DateTime(), nullable=True, comment='最近一次重算时原始数据的最新时间，读时校验用'),
    )
    op.add_column(
        'test_report_summary',
        sa.Column('raw_purged_at', sa.DateTime(), nullable=True, comment='原始记录被清理的时间，非空后汇总冻结不再重算'),
    )


def downgrade() -> None:
    # 注意：回滚要求同一 block 下只剩一个文件，否则旧的三列唯一索引建不起来
    op.drop_column('test_report_summary', 'raw_purged_at')
    op.drop_column('test_report_summary', 'last_event_time')
    op.drop_index(op.f('ix_test_report_upload_log_upload_time'), table_name='test_report_upload_log')
    op.drop_column('test_report_upload_log', 'task_name')
    op.drop_index('idx_task_round_block_file', table_name='test_report_upload_log')
    op.create_index(
        'idx_task_round_block', 'test_report_upload_log',
        ['task_project_id', 'round', 'testcase_block_id'], unique=True,
    )
