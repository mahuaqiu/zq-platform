"""scenario replay: scenario_scenario / scenario_step / scenario_screenshot

Revision ID: 20261115_scenario
"""
from alembic import op
import sqlalchemy as sa

revision = "20261115_scenario"
down_revision = "b2d4e6f8a0c1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scenario_scenario",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("namespace", sa.String(50), nullable=False),
        sa.Column("users_config", sa.JSON(), nullable=False),
        sa.Column("machines", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("recording_session_id", sa.String(50), nullable=True),
        sa.Column("recording_started_at", sa.DateTime(), nullable=True),
        sa.Column("sort", sa.Integer(), server_default="0"),
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("sys_create_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_update_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_creator_id", sa.String(50), nullable=True),
        sa.Column("sys_modifier_id", sa.String(50), nullable=True),
    )
    op.create_index("ix_scenario_status", "scenario_scenario", ["status"])
    op.create_index("ix_scenario_create", "scenario_scenario", ["sys_create_datetime"])

    op.create_table(
        "scenario_step",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("scenario_id", sa.String(50), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("user", sa.String(10), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="recorded"),
        sa.Column("action_type", sa.String(40), nullable=False),
        sa.Column("action_params", sa.JSON(), nullable=False),
        sa.Column("screenshot_id", sa.String(50), nullable=True),
        sa.Column("extra_shots", sa.JSON(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("sort", sa.Integer(), server_default="0"),
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("sys_create_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_update_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_creator_id", sa.String(50), nullable=True),
        sa.Column("sys_modifier_id", sa.String(50), nullable=True),
    )
    op.create_index("ix_scenario_step_scenario_seq", "scenario_step", ["scenario_id", "seq"])

    op.create_table(
        "scenario_screenshot",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("scenario_id", sa.String(50), nullable=False),
        sa.Column("file_path", sa.String(255), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("ocr_result", sa.JSON(), nullable=True),
        sa.Column("sort", sa.Integer(), server_default="0"),
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("sys_create_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_update_datetime", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("sys_creator_id", sa.String(50), nullable=True),
        sa.Column("sys_modifier_id", sa.String(50), nullable=True),
    )
    op.create_index("ix_scenario_screenshot_scenario", "scenario_screenshot", ["scenario_id"])


def downgrade():
    op.drop_table("scenario_screenshot")
    op.drop_table("scenario_step")
    op.drop_table("scenario_scenario")
