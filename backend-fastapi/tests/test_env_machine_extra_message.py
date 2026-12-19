#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-19
@File: test_env_machine_extra_message.py
@Desc: 扩展信息「多标签共用一份配置」回归测试：解析、校验、合并，以及申请/启用/导入流程
"""
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from core.env_machine.api import update_env_machine
from core.env_machine.extra_message import (
    first_tag_config_error,
    get_tag_config,
    merge_tag_configs,
    split_tags,
    tag_config_error,
    tag_overlap_error,
)
from core.env_machine.model import EnvMachine
from core.env_machine.pool_manager import EnvPoolManager
from core.env_machine.schema import EnvMachineUpdateRequest
from core.env_machine.service import EnvMachineService

ACCOUNT = {"account": "tester", "password": "secret-pwd"}
OTHER = {"account": "webrtc", "password": "another-pwd"}


class TestSplitTags:
    def test_supports_ascii_comma_chinese_comma_and_pause(self) -> None:
        assert split_tags("windows_a,windows_b，windows_c、web_test") == [
            "windows_a", "windows_b", "windows_c", "web_test",
        ]

    def test_drops_blank_items(self) -> None:
        assert split_tags(None) == []
        assert split_tags("  , , ") == []
        assert split_tags(" a ,, b ") == ["a", "b"]


class TestGetTagConfig:
    def test_reads_single_tag_key(self) -> None:
        assert get_tag_config({"web_test": OTHER}, "web_test") == OTHER

    def test_reads_shared_config_from_merged_key(self) -> None:
        extra = {"windows_a,windows_b,windows_c": ACCOUNT, "web_test": OTHER}
        for tag in ("windows_a", "windows_b", "windows_c"):
            assert get_tag_config(extra, tag) == ACCOUNT

    def test_supports_chinese_separators_and_spaces_in_key(self) -> None:
        assert get_tag_config({"windows_a， windows_b": ACCOUNT}, "windows_b") == ACCOUNT

    def test_returns_none_when_missing_or_not_an_object(self) -> None:
        assert get_tag_config({"windows_a": ACCOUNT}, "windows_b") is None
        assert get_tag_config({"windows_a": "text"}, "windows_a") is None
        assert get_tag_config(None, "windows_a") is None
        assert get_tag_config("text", "windows_a") is None

    def test_first_matching_key_wins_for_duplicate_tags(self) -> None:
        extra = {"windows_a,windows_b": ACCOUNT, "windows_b": OTHER}
        assert get_tag_config(extra, "windows_b") == ACCOUNT


class TestTagConfigError:
    def test_passes_when_every_tag_in_mark_has_a_config(self) -> None:
        extra = {"windows_a,windows_b,windows_c": ACCOUNT, "web_test": OTHER}
        assert first_tag_config_error(extra, "windows_c,web_test，windows_a") is None

    def test_reports_first_tag_without_config(self) -> None:
        assert (
            first_tag_config_error({"windows_a,windows_b": ACCOUNT}, "windows_a,windows_c")
            == "标签 'windows_c' 在扩展信息中缺少对应配置"
        )

    def test_empty_config_counts_as_missing_and_non_object_is_reported(self) -> None:
        assert tag_config_error({"web": {}}, "web") == "标签 'web' 在扩展信息中缺少对应配置"
        assert tag_config_error({"web": "text"}, "web") == "标签 'web' 的配置必须是对象格式"

    def test_empty_mark_passes(self) -> None:
        assert first_tag_config_error({}, None) is None
        assert first_tag_config_error({}, " , ") is None


class TestMergeTagConfigs:
    def test_merges_tags_sharing_identical_config(self) -> None:
        extra = {
            "windows_b": ACCOUNT,
            "web_test": OTHER,
            "windows_a": ACCOUNT,
            "windows_c": ACCOUNT,
        }
        result = merge_tag_configs(extra)
        assert result.merged == {
            "windows_b,windows_a,windows_c": ACCOUNT,
            "web_test": OTHER,
        }
        assert result.conflicts == []

    def test_ignores_key_order_inside_the_config(self) -> None:
        extra = {
            "a": {"account": "tester", "password": "secret-pwd", "extra": {"y": 1, "x": 2}},
            "b": {"password": "secret-pwd", "account": "tester", "extra": {"x": 2, "y": 1}},
        }
        assert merge_tag_configs(extra).merged == {"a,b": extra["a"]}

    def test_keeps_non_object_fields_in_place(self) -> None:
        extra = {
            "account": "root",
            "a": ACCOUNT,
            "port": 22,
            "b": ACCOUNT,
        }
        assert merge_tag_configs(extra).merged == {
            "account": "root",
            "a,b": ACCOUNT,
            "port": 22,
        }

    def test_normalizes_separators_and_duplicate_tags(self) -> None:
        extra = {"a，b": ACCOUNT, "b": ACCOUNT, "c、a": ACCOUNT}
        assert merge_tag_configs(extra).merged == {"a,b,c": ACCOUNT}

    def test_does_not_merge_different_configs(self) -> None:
        extra = {"a": ACCOUNT, "b": OTHER}
        assert merge_tag_configs(extra).merged is None
        assert [group.key for group in merge_tag_configs(extra).groups] == ["a", "b"]

    def test_refuses_to_merge_when_a_tag_has_two_different_configs(self) -> None:
        extra = {"a,b": ACCOUNT, "b": OTHER, "c": ACCOUNT}
        result = merge_tag_configs(extra)
        assert result.merged is None
        assert result.conflicts == ["b"]

    def test_is_idempotent(self) -> None:
        extra = {"a": ACCOUNT, "b": ACCOUNT, "web": OTHER}
        merged = merge_tag_configs(extra).merged
        assert merge_tag_configs(merged).merged is None

    def test_handles_empty_and_invalid_input(self) -> None:
        assert merge_tag_configs({}).merged is None
        assert merge_tag_configs(None).merged is None
        assert merge_tag_configs([1, 2]).groups == []

    def test_leaves_object_under_a_key_without_tags_untouched(self) -> None:
        extra = {"": ACCOUNT, "a": ACCOUNT}
        assert merge_tag_configs(extra).merged is None


def _pooled_machine(machine_id: str, mark: str, extra_message: dict) -> dict:
    return {
        "id": machine_id,
        "ip": "10.0.0.1",
        "port": "8088",
        "device_type": "windows",
        "device_sn": None,
        "status": "online",
        "available": True,
        "mark": mark,
        "is_virtual": False,
        "extra_message": extra_message,
    }


class TestAllocate:
    """申请流程：合并后的 key 不影响按标签匹配，各标签都拿到共用配置里的账号字段"""

    def _allocate(self, request_tag: str):
        machine = _pooled_machine(
            "m1", "windows_a,windows_b,windows_c,web_test",
            {"windows_a,windows_b,windows_c": ACCOUNT, "web_test": OTHER},
        )
        return EnvPoolManager._allocate_single({"m1": machine}, request_tag, set(), set())

    @pytest.mark.parametrize("tag", ["windows_a", "windows_b", "windows_c"])
    def test_every_tag_of_a_merged_key_gets_the_shared_config(self, tag: str) -> None:
        allocated = self._allocate(tag)
        assert allocated["id"] == "m1"
        assert allocated["account"] == "tester"
        assert allocated["password"] == "secret-pwd"

    def test_single_tag_key_still_works(self) -> None:
        allocated = self._allocate("web_test")
        assert allocated["account"] == "webrtc"

    def test_tag_without_config_returns_base_fields_only(self) -> None:
        machine = _pooled_machine("m1", "web_test", {"windows_a,windows_b": ACCOUNT})
        allocated = EnvPoolManager._allocate_single({"m1": machine}, "web_test", set(), set())
        assert allocated == {
            "id": "m1", "ip": "10.0.0.1", "device_type": "web",
            "port": "8088", "device_sn": None,
        }


def _machine(machine_id: str, mark: str, extra_message):
    machine = MagicMock()
    machine.id = machine_id
    machine.ip = "10.0.0.1"
    machine.mark = mark
    machine.extra_message = extra_message
    machine.available = False
    return machine


class TestBatchEnable:
    async def test_enables_device_whose_tags_share_one_config(self) -> None:
        machine = _machine("m1", "windows_a,windows_b", {"windows_a,windows_b": ACCOUNT})
        db = MagicMock()
        db.commit = AsyncMock()
        with patch.object(EnvMachineService, "get_by_ids", AsyncMock(return_value=[machine])):
            success_count, skipped = await EnvMachineService.batch_enable_with_validation(db, ["m1"])

        assert (success_count, skipped) == (1, [])
        assert machine.available is True

    async def test_skips_device_when_a_tag_has_no_config(self) -> None:
        machine = _machine("m1", "windows_a,windows_c", {"windows_a,windows_b": ACCOUNT})
        db = MagicMock()
        db.commit = AsyncMock()
        with patch.object(EnvMachineService, "get_by_ids", AsyncMock(return_value=[machine])):
            success_count, skipped = await EnvMachineService.batch_enable_with_validation(db, ["m1"])

        assert success_count == 0
        assert machine.available is False
        assert [item["reason"] for item in skipped] == ["标签 'windows_c' 在扩展信息中缺少对应配置"]


class TestVirtualImport:
    def test_accepts_merged_key(self) -> None:
        machine, error = EnvMachineService._virtual_import_processor({
            "namespace": "meeting_gamma",
            "device_type": "windows",
            "ip": "192.168.1.100",
            "mark": "windows_a,windows_b",
            "extra_message": '{"windows_a,windows_b": {"account": "test", "password": "xxx"}}',
        })
        assert error is None
        assert machine.extra_message == {
            "windows_a,windows_b": {"account": "test", "password": "xxx"},
        }

    def test_rejects_tag_missing_from_merged_keys(self) -> None:
        machine, error = EnvMachineService._virtual_import_processor({
            "namespace": "meeting_gamma",
            "device_type": "windows",
            "ip": "192.168.1.100",
            "mark": "windows_a,windows_c",
            "extra_message": '{"windows_a,windows_b": {"account": "test"}}',
        })
        assert machine is None
        assert error == "标签 'windows_c' 在扩展信息中缺少对应配置"

    def test_rejects_tag_listed_in_two_keys(self) -> None:
        machine, error = EnvMachineService._virtual_import_processor({
            "namespace": "meeting_gamma",
            "device_type": "windows",
            "ip": "192.168.1.100",
            "mark": "windows_a,windows_b",
            "extra_message": '{"windows_a,windows_b": {"account": "test"}, "windows_b": {"account": "other"}}',
        })
        assert machine is None
        assert error is not None
        assert error.startswith("标签 'windows_b' 同时出现在")


class TestExtraMessageSearch:
    """扩展信息模糊查询：json 列里中文存成 \\uXXXX 转义，必须先转 jsonb 再转 text 才能搜到"""

    class _CaptureDb:
        def __init__(self):
            self.statements = []

        async def execute(self, stmt, *args, **kwargs):
            self.statements.append(stmt)
            result = MagicMock()
            result.scalar.return_value = 0
            result.scalars.return_value.all.return_value = []
            return result

    async def test_searches_against_jsonb_text(self) -> None:
        db = self._CaptureDb()
        await EnvMachineService.get_list_with_filters(db, extra_message="张三", page=1, page_size=20)

        compiled = db.statements[-1].compile(dialect=postgresql.dialect())
        sql = " ".join(str(compiled).split())
        assert "CAST(CAST(env_machine.extra_message AS JSONB) AS TEXT)" in sql
        assert compiled.params["param_1"] == "%张三%"

    async def test_escapes_like_wildcards(self) -> None:
        db = self._CaptureDb()
        await EnvMachineService.get_list_with_filters(db, extra_message="50%_a", page=1, page_size=20)

        compiled = db.statements[-1].compile(dialect=postgresql.dialect())
        assert compiled.params["param_1"] == "%50\\%\\_a%"

    async def test_other_filters_do_not_touch_extra_message(self) -> None:
        db = self._CaptureDb()
        await EnvMachineService.get_list_with_filters(db, ip="10.0.0.1", page=1, page_size=20)

        sql = str(db.statements[-1].compile(dialect=postgresql.dialect()))
        assert "JSONB" not in sql


class TestTagOverlapError:
    """同一个标签只能出现在一个配置 key 里"""

    def test_passes_when_each_tag_appears_in_one_key(self) -> None:
        extra = {"windows_a,windows_b": ACCOUNT, "web_test": OTHER}
        assert tag_overlap_error(extra) is None

    def test_reports_a_tag_listed_in_two_keys(self) -> None:
        error = tag_overlap_error({"windows_a,windows_b": ACCOUNT, "windows_b": OTHER})
        assert error == (
            "标签 'windows_b' 同时出现在 \"windows_a,windows_b\", \"windows_b\" 里，"
            "同一标签只能保留一份配置：请删掉多余的，或把它们合并成一个用逗号分隔标签的 key"
        )

    def test_reports_overlap_even_when_configs_are_identical(self) -> None:
        assert tag_overlap_error({"windows_a,windows_b": ACCOUNT, "windows_b,windows_a": ACCOUNT}) is not None

    def test_ignores_plain_fields_and_a_tag_repeated_inside_one_key(self) -> None:
        assert tag_overlap_error({"account": "root", "windows_a,windows_a": ACCOUNT, "port": 22}) is None

    def test_handles_invalid_input(self) -> None:
        assert tag_overlap_error(None) is None
        assert tag_overlap_error("text") is None


def _stored_machine() -> EnvMachine:
    return EnvMachine(
        id="m1",
        namespace="meeting_public",
        device_type="windows",
        ip="10.0.0.1",
        port="8088",
        device_sn=None,
        mark="windows_a",
        available=False,
        is_virtual=False,
        status="online",
        sync_time=datetime(2026, 12, 19),
        sort=0,
        is_deleted=False,
    )


class TestUpdateEndpoint:
    """保存接口：标签出现在多个配置 key 里时拒绝保存，不写库"""

    async def test_rejects_overlapping_tags_without_saving(self) -> None:
        machine = _stored_machine()
        db = MagicMock()
        db.commit = AsyncMock()
        data = EnvMachineUpdateRequest(
            mark="windows_a,windows_b",
            extra_message={"windows_a,windows_b": ACCOUNT, "windows_b": OTHER},
        )
        with patch.object(EnvMachineService, "get_by_id", AsyncMock(return_value=machine)):
            with pytest.raises(HTTPException) as exc_info:
                await update_env_machine("m1", data, db)

        assert exc_info.value.status_code == 400
        assert "标签 'windows_b' 同时出现在" in exc_info.value.detail
        db.commit.assert_not_awaited()
        assert machine.extra_message is None

    async def test_accepts_a_shared_key_and_saves(self) -> None:
        machine = _stored_machine()
        db = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()
        data = EnvMachineUpdateRequest(
            mark="windows_a,windows_b",
            extra_message={"windows_a,windows_b": ACCOUNT},
        )
        with (
            patch.object(EnvMachineService, "get_by_id", AsyncMock(return_value=machine)),
            patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()),
        ):
            response = await update_env_machine("m1", data, db)

        assert response.extra_message == {"windows_a,windows_b": ACCOUNT}
        db.commit.assert_awaited_once()

    async def test_saving_without_extra_message_skips_the_check(self) -> None:
        # 只改备注这类不带扩展信息的保存不需要校验
        machine = _stored_machine()
        db = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()
        with (
            patch.object(EnvMachineService, "get_by_id", AsyncMock(return_value=machine)),
            patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()),
        ):
            response = await update_env_machine("m1", EnvMachineUpdateRequest(note="只改备注"), db)

        assert response.note == "只改备注"
        db.commit.assert_awaited_once()
