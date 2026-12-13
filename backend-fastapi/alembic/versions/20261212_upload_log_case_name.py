"""add case_name to test_report_upload_log

Revision ID: 20261212_upload_log_case_name
Revises: 20261206_device_version
Create Date: 2026-12-12

上传日志一行是一条用例的一次执行，成功与失败都会上传 HTML。
执行器上报时带上用例名称后，成功的记录也能对上是哪条用例。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20261212_upload_log_case_name'
down_revision: Union[str, None] = '20261206_device_version'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'test_report_upload_log',
        sa.Column('case_name', sa.String(length=200), nullable=True,
                  comment='用例名称（上报时可选携带，成功与失败都带）'),
    )


def downgrade() -> None:
    op.drop_column('test_report_upload_log', 'case_name')
