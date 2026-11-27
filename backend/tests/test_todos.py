"""待办 CRUD 单测（走真实 SQLite 临时库）。"""
import pytest

from app import todos
from app.llm import TZ


def test_add_and_get():
    todo = todos.add("dev-todo", "交数据库作业", "2026-11-19T15:00:00+08:00")
    assert todo["id"] > 0
    assert todo["title"] == "交数据库作业"
    assert todo["done"] == 0
    assert todos.get("dev-todo", todo["id"])["title"] == "交数据库作业"


def test_open_list_orders_by_due():
    dev = "dev-todo-order"
    todos.add(dev, "没时间的事")
    todos.add(dev, "明天的事", "2026-11-19T09:00:00+08:00")
    todos.add(dev, "今天的事", "2026-11-18T22:00:00+08:00")
    open_items = todos.list_open(dev)
    assert [item["title"] for item in open_items] == ["今天的事", "明天的事", "没时间的事"]


def test_mark_done_moves_out_of_open_list():
    dev = "dev-todo-done"
    todo = todos.add(dev, "取快递")
    todos.mark_done(dev, todo["id"])
    assert todos.list_open(dev) == []
    done = todos.list_done(dev)
    assert done and done[0]["done"] == 1
    assert done[0]["done_at"]


def test_remove_is_undo():
    dev = "dev-todo-undo"
    todo = todos.add(dev, "买电池")
    assert todos.remove(dev, todo["id"]) is True
    assert todos.remove(dev, todo["id"]) is False  # 第二次没得删
    assert todos.list_open(dev) == []


def test_device_isolation():
    todos.add("dev-a", "A 的事")
    todos.add("dev-b", "B 的事")
    assert [t["title"] for t in todos.list_open("dev-a")] == ["A 的事"]
    assert [t["title"] for t in todos.list_open("dev-b")] == ["B 的事"]


def test_find_open_by_title_unique_substring_and_no_fallback():
    dev = "dev-todo-find"
    todos.add(dev, "交数据库期中报告")
    # 模糊命中
    found = todos.find_open_by_title(dev, "数据库")
    assert found is not None and "数据库" in found["title"]
    assert todos.find_open_by_title(dev, "完全不相关") is None


@pytest.mark.parametrize("query", ["牛奶", "买牛奶"])
def test_find_open_by_title_rejects_ambiguous_matches(query):
    dev = "dev-ambiguous-" + query
    todos.add(dev, "买牛奶")
    todos.add(dev, "买牛奶" if query == "买牛奶" else "买牛奶和面包")
    with pytest.raises(todos.AmbiguousTodoError):
        todos.find_open_by_title(dev, query)
    assert todos.count_open(dev) == 2


def test_exact_title_takes_priority_over_partial_matches():
    dev = "dev-exact"
    exact = todos.add(dev, "买牛奶")
    todos.add(dev, "买牛奶和面包")
    assert todos.find_open_by_title(dev, " 买牛奶 ")["id"] == exact["id"]


@pytest.mark.parametrize("query", ["%", "_", "   "])
def test_completion_title_is_literal_and_not_sql_wildcard(query):
    dev = "dev-literal-" + query
    todos.add(dev, "买牛奶")
    assert todos.find_open_by_title(dev, query) is None


def test_completion_only_matches_own_open_items():
    dev = "dev-match-isolation"
    done = todos.add(dev, "买牛奶")
    todos.mark_done(dev, done["id"])
    todos.add("other-device-match", "买牛奶")
    assert todos.find_open_by_title(dev, "买牛奶") is None


def test_empty_title_rejected():
    with pytest.raises(ValueError):
        todos.add("dev-x", "   ")


def test_timezone_is_plus8():
    from datetime import datetime

    assert datetime.now(TZ).utcoffset().total_seconds() == 8 * 3600
