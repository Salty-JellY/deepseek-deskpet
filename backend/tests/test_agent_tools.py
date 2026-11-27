"""工具闭环：隔离库、真实事务/回滚/计数/权限，模型与设备用替身。"""
import asyncio
import json
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from app import agent_tools, db, llm, pipeline, profiles, todo_tools, todos, updates
from app.tool_contracts import Add, Confirm, Query, Select, Update, validate_calls


@pytest.fixture
def device(request):
    todo_tools._contexts.clear()
    return "tools-" + request.node.name


def seed(device, count, *, done=0):
    ids = []
    for i in range(count):
        item = todos.add(device, f"事项{i}")
        if i < done:
            todos.set_done(device, item["id"], True)
        ids.append(item["id"])
    return ids


def count(device):
    return todos.display_snapshot(device, 24)["total"]


def test_clear_all_exceeds_screen_window_and_undo_restores_exact_rows(device):
    ids = seed(device, 30, done=12)
    seed(device + "-other", 2)
    before = todos.list_all(device)
    proposed = todo_tools.mutate(device, "todo_delete", Select(scope="all"))
    assert proposed["changed"] == 0 and "30件" in proposed["reply"] and count(device) == 30
    assert todo_tools.confirm(device, "confirm", "好")["changed"] == 0
    result = todo_tools.confirm(device, "confirm", "确认清空全部待办")
    assert result["changed"] == 30 and count(device) == 0
    assert count(device + "-other") == 2
    assert todo_tools.undo(device)["changed"] == 30
    assert todos.list_all(device) == before
    assert todo_tools.undo(device)["changed"] == 0


def test_clear_done_keeps_open_and_latest_undo_only(device):
    seed(device, 5, done=3)
    todo_tools.mutate(device, "todo_delete", Select(scope="filtered", status="done"))
    assert todo_tools.confirm(device, "confirm", "确认删除")["changed"] == 3
    assert count(device) == 2
    todo_tools.mutate(device, "todo_add", Add(title="新事项"))
    todo_tools.undo(device)
    assert count(device) == 2  # undo last add, not the older clear


@pytest.mark.parametrize("change", ["insert", "touch", "delete"])
def test_pending_delete_rejects_any_intervening_writer(device, change):
    ids = seed(device, 2)
    todo_tools.mutate(device, "todo_delete", Select(scope="all"))
    if change == "insert":
        todos.add(device, "后来新增")
    elif change == "touch":
        todos.set_done(device, ids[0], True)
    else:
        todos.remove(device, ids[0])
    before = todos.list_all(device)
    with pytest.raises(ValueError, match="变化"):
        todo_tools.confirm(device, "confirm", "确认删除")
    assert todos.list_all(device) == before


@pytest.mark.parametrize("phrase", ["确认", "好", "不要确认删除", "我只是举例说确认删除", "是不是说确认删除就会清空", "取消"])
def test_model_cannot_manufacture_delete_confirmation(device, phrase):
    seed(device, 2)
    todo_tools.mutate(device, "todo_delete", Select(scope="all"))
    assert todo_tools.confirm(device, "confirm", phrase)["changed"] == 0
    assert count(device) == 2


def test_confirm_cancel_expiry_and_other_device(device, monkeypatch):
    seed(device, 2)
    todo_tools.mutate(device, "todo_delete", Select(scope="all"))
    assert todo_tools.confirm("other", "confirm", "确认删除")["changed"] == 0
    todo_tools.confirm(device, "cancel", "取消")
    assert todo_tools.confirm(device, "confirm", "确认删除")["changed"] == 0
    todo_tools.mutate(device, "todo_delete", Select(scope="all"))
    todo_tools.context(device).pending["until"] = -1
    assert todo_tools.confirm(device, "confirm", "确认删除")["changed"] == 0
    assert count(device) == 2


def test_edit_rename_due_clear_done_and_reopen(device):
    todo_tools.mutate(device, "todo_add", Add(title="买牛奶"))
    future = (datetime.now(llm.TZ) + timedelta(days=1)).isoformat()
    result = todo_tools.mutate(device, "todo_update", Update(title="买牛奶", new_title="买酸奶", due_at=future, done=True))
    assert result["changed"] == 1 and "买酸奶" in result["reply"]
    item = todos.list_all(device)[0]
    assert item["title"] == "买酸奶" and item["done"] == 1 and item["due_at"]
    todo_tools.mutate(device, "todo_update", Update(last=True, due_at=None, done=False))
    item = todos.list_all(device)[0]
    assert item["due_at"] is None and item["done"] == 0 and item["done_at"] is None


def test_bulk_complete_is_not_bulk_delete(device):
    seed(device, 28)
    result = todo_tools.mutate(device, "todo_update", Update(scope="all", done=True))
    assert result["changed"] == 28 and count(device) == 28 and todos.count_open(device) == 0
    todo_tools.undo(device)
    assert todos.count_open(device) == 28


def test_idempotent_update_preserves_undo(device):
    todo_tools.mutate(device, "todo_add", Add(title="买牛奶"))
    assert todo_tools.mutate(device, "todo_update", Update(title="买牛奶", done=False))["changed"] == 0
    todo_tools.undo(device)
    assert count(device) == 0


def test_duplicates_require_query_position_and_stale_position_rejected(device):
    todos.add(device, "买牛奶")
    todos.add(device, "买牛奶")
    with pytest.raises(ValueError, match="多条"):
        todo_tools.mutate(device, "todo_delete", Select(title="买牛奶"))
    first = todo_tools.query(device, Query())
    todo_tools.mutate(device, "todo_update", Update(position=2, done=True))
    assert todos.get(device, first["ids"][1])["done"] == 1
    todo_tools.query(device, Query(status="all"))
    todos.add(device, "新增")
    with pytest.raises(ValueError, match="变化"):
        todo_tools.mutate(device, "todo_delete", Select(position=1))


def test_literal_substring_and_no_fallback(device):
    todos.add(device, "买100%牛奶")
    todos.add(device, "买酸奶")
    assert todo_tools.mutate(device, "todo_delete", Select(title="不存在"))["changed"] == 0
    assert todo_tools.mutate(device, "todo_delete", Select(title="%"))["changed"] == 1
    assert count(device) == 1


def test_pagination_exact_counts_and_filters(device):
    seed(device, 8, done=2)
    first = todo_tools.query(device, Query(status="open"))
    second = todo_tools.query(device, Query(page="next"))
    assert first["total"] == second["total"] == 6
    assert len(set(first["ids"] + second["ids"])) == 6
    assert todo_tools.query(device, Query(page="next"))["ids"] == []
    assert todo_tools.query(device, Query(status="done"))["total"] == 2
    todo_tools.mutate(device, "todo_add", Add(title="日程标题", due_at=(datetime.now(llm.TZ) + timedelta(days=2)).isoformat()))
    day = (datetime.now(llm.TZ) + timedelta(days=2)).date().isoformat()
    assert todo_tools.query(device, Query(due_date=day))["total"] == 1


def test_undo_refuses_touch_conflict_and_prunes_expired(device):
    todo_tools.mutate(device, "todo_add", Add(title="买牛奶"))
    row = todos.list_all(device)[0]
    todos.set_done(device, row["id"], True)
    assert todo_tools.undo(device)["changed"] == 0 and count(device) == 1
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE todo_undo_meta SET expires_at=0 WHERE device_id=?", (device,))
    todo_tools.prune()
    assert todo_tools.undo(device)["changed"] == 0
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM todo_undo_rows WHERE device_id=?", (device,)).fetchone()[0] == 0


def test_failed_transaction_keeps_original_and_undo(device, monkeypatch):
    todo_tools.mutate(device, "todo_add", Add(title="买牛奶"))
    original = todo_tools._after
    def failure(*a, **kw):
        raise RuntimeError("simulated transaction failure")
    monkeypatch.setattr(todo_tools, "_after", failure)
    with pytest.raises(RuntimeError):
        todo_tools.mutate(device, "todo_delete", Select(title="买牛奶"))
    assert count(device) == 1
    monkeypatch.setattr(todo_tools, "_after", original)
    assert todo_tools.undo(device)["changed"] == 1 and count(device) == 0


@pytest.mark.parametrize("calls", [
    [{"name": "todo_delete", "arguments": {"scope": "all", "device_id": "victim"}}],
    [{"name": "todo_update", "arguments": {"title": "x", "done": "false"}}],
    [{"name": "todo_delete", "arguments": {"scope": "filtered"}}],
    [{"name": "todo_delete", "arguments": {"scope": "all", "title": "x"}}],
    [{"name": "todo_update", "arguments": {"title": "x"}}],
    [{"name": "todo_update", "arguments": {"scope": "all", "new_title": "x"}}],
    [{"name": "todo_confirm", "arguments": {"action": "confirm"}}, {"name": "todo_delete", "arguments": {"scope": "all"}}],
    [{"name": "todo_add", "arguments": {"title": "x"}}] * 5,
    [{"name": "execute_shell", "arguments": {}}],
])
def test_strict_tool_contracts_reject_unsafe_or_ambiguous_arguments(calls):
    with pytest.raises(ValueError):
        validate_calls(calls)


@pytest.fixture
def pushes(monkeypatch):
    sent = []
    async def push(device):
        sent.append(device)
    monkeypatch.setattr(updates, "push_todos", push)
    return sent


async def execute(device, calls, **kwargs):
    return await agent_tools.execute(device, calls, profile=kwargs.pop("profile", profiles.DEFAULT_PROFILE), text=kwargs.pop("text", "请求"), **kwargs)


@pytest.mark.asyncio
async def test_batch_prevalidation_permissions_and_success_receipts(device, pushes):
    invalid = [{"name": "todo_add", "arguments": {"title": "牛奶"}}, {"name": "todo_update", "arguments": {"title": "x", "due_at": "2020-01-01"}}]
    result = await execute(device, invalid)
    assert count(device) == 0 and not pushes
    denied = profiles.AssistantProfile(todo_write=False)
    result = await execute(device, [{"name": "todo_delete", "arguments": {"scope": "all"}}], profile=denied)
    assert "已关闭" in result[0]["reply"] and not pushes
    result = await execute(device, [{"name": "todo_add", "arguments": {"title": "牛奶"}}, {"name": "todo_add", "arguments": {"title": "快递"}}])
    assert [r["changed"] for r in result] == [1, 1] and len(pushes) == 2
    assert count(device) == 2


@pytest.mark.asyncio
async def test_pending_stops_following_actions_and_push_failure_not_storage_failure(device, pushes, monkeypatch):
    seed(device, 2)
    result = await execute(device, [{"name": "todo_delete", "arguments": {"scope": "all"}}, {"name": "todo_add", "arguments": {"title": "不应新增"}}])
    assert len(result) == 1 and "后续" in result[0]["reply"] and not pushes and count(device) == 2
    async def broken(_):
        raise RuntimeError("offline")
    monkeypatch.setattr(updates, "push_todos", broken)
    result = await execute(device, [{"name": "todo_add", "arguments": {"title": "已保存"}}])
    assert result[0]["changed"] == 1 and "已保存" in result[0]["reply"] and count(device) == 3


def test_contexts_and_undo_metadata_are_bounded(device):
    for i in range(20):
        todo_tools.mutate(f"{device}-{i}", "todo_add", Add(title="事项"))
    assert len(todo_tools._contexts) == 16
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM todo_undo_meta").fetchone()[0] <= 16


@pytest.mark.asyncio
async def test_parser_accepts_native_tools_and_rejects_fifth(monkeypatch):
    requests = []
    calls = [{"function": {"name": "todo_delete", "arguments": json.dumps({"scope": "all"})}}]
    async def chat(body, **_):
        requests.append(body)
        return {"tool_calls": calls}
    monkeypatch.setattr(llm, "_chat", chat)
    result = await llm.parse_intent("所有待办全部清理掉")
    assert result.raw["calls"] == [{"name": "todo_delete", "arguments": {"scope": "all"}}]
    assert "parse_intent" not in {t["function"]["name"] for t in requests[0]["tools"]}
    calls *= 5
    with pytest.raises(llm.IntentError):
        await llm.parse_intent("清空")


def test_undo_stores_only_affected_rows_and_survives_context_loss(device):
    ids = seed(device, 30)
    todo_tools.mutate(device, "todo_add", Add(title="新的一条"))
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM todo_undo_rows WHERE device_id=?", (device,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM todo_undo_targets WHERE device_id=?", (device,)).fetchone()[0] == 1
    todo_tools._contexts.clear()  # simulate process restart; undo data is persisted
    assert todo_tools.undo(device)["changed"] == 1 and count(device) == 30
    todo_tools.mutate(device, "todo_update", Update(title="事项0", done=True))
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM todo_undo_rows WHERE device_id=?", (device,)).fetchone()[0] == 1
    assert todo_tools.undo(device)["changed"] == 1
    assert todos.get(device, ids[0])["done"] == 0


@pytest.mark.asyncio
async def test_same_plan_query_positions_remain_stable_after_first_update(device, pushes):
    ids = seed(device, 3)
    todo_tools.query(device, Query())
    result = await execute(device, [
        {"name": "todo_update", "arguments": {"position": 1, "done": True}},
        {"name": "todo_update", "arguments": {"position": 2, "done": True}},
    ])
    assert [r["changed"] for r in result] == [1, 1]
    assert [todos.get(device, i)["done"] for i in ids] == [1, 1, 0]


@pytest.mark.asyncio
async def test_concurrent_touch_invalidates_remaining_query_positions(device, monkeypatch):
    ids = seed(device, 3)
    todo_tools.query(device, Query())
    async def touched(_):
        todos.set_done(device, ids[2], True)
    monkeypatch.setattr(updates, "push_todos", touched)
    result = await execute(device, [
        {"name": "todo_update", "arguments": {"position": 1, "done": True}},
        {"name": "todo_update", "arguments": {"position": 2, "done": True}},
    ])
    assert result[0]["changed"] == 1 and result[1]["error"] == "validation"
    assert todos.get(device, ids[1])["done"] == 0


@pytest.mark.asyncio
async def test_add_then_modify_last_targets_newly_added_row(device, pushes):
    todo_tools.mutate(device, "todo_add", Add(title="旧事项"))
    result = await execute(device, [
        {"name": "todo_add", "arguments": {"title": "新事项"}},
        {"name": "todo_update", "arguments": {"last": True, "done": True}},
    ])
    assert [r["changed"] for r in result] == [1, 1]
    assert [row["done"] for row in todos.list_all(device)] == [0, 1]


@pytest.mark.asyncio
async def test_mixed_query_receipt_does_not_retain_unspoken_ordinals_or_skip_items(device, pushes):
    seed(device, 5)
    result = await execute(device, [
        {"name": "capabilities", "arguments": {}},
        {"name": "todo_query", "arguments": {}},
    ])
    assert "共5件" in result[-1]["reply"] and "序号" in result[-1]["reply"]
    assert todo_tools.context(device).page_ids == []
    with pytest.raises(ValueError):
        todo_tools.query(device, Query(page="next"))


def test_long_batch_receipt_keeps_count_confirmation_and_later_failure():
    outcome = {"pending": True, "scope_label": "标题" * 40, "count": 125,
               "reply": "很长的筛选范围。后续操作尚未执行。"}
    receipt = pipeline._tool_receipt(outcome)
    assert len(receipt) <= 90 and "125件" in receipt and "确认删除" in receipt and "后续尚未执行" in receipt
    assert "没有执行" in pipeline._tool_receipt({"reply": "设备回执超时，这次没有执行。"})
