"""短期记忆的设备隔离、整轮容量和过期边界。"""
from app.conversation import ConversationMemory, IDLE_TTL_S, MAX_CHARS, MAX_DEVICES, MAX_TURNS


def test_history_is_device_isolated_and_returns_independent_messages():
    memory = ConversationMemory()
    memory.remember("a", "我叫小鱼", "你好小鱼")
    assert memory.history("b") == []
    snapshot = memory.history("a")
    snapshot[0]["content"] = "changed"
    snapshot.append({"role": "system", "content": "injected"})
    assert memory.history("a") == [
        {"role": "user", "content": "我叫小鱼"},
        {"role": "assistant", "content": "你好小鱼"},
    ]


def test_history_evicts_oldest_complete_turn_after_six():
    memory = ConversationMemory()
    for index in range(MAX_TURNS + 1):
        memory.remember("a", f"问题{index}", f"回答{index}")
    history = memory.history("a")
    assert len(history) == MAX_TURNS * 2
    assert history[0]["content"] == "问题1"
    assert history[-1]["content"] == f"回答{MAX_TURNS}"


def test_character_budget_evicts_whole_turns():
    memory = ConversationMemory()
    for index in range(6):
        memory.remember("a", str(index) * 800, "答" * 300)
    history = memory.history("a")
    assert sum(len(item["content"]) for item in history) <= MAX_CHARS
    assert len(history) == 10
    assert history[0]["content"].startswith("1")


def test_history_expires_at_ten_minutes_without_read_extending_ttl():
    now = [0.0]
    memory = ConversationMemory(clock=lambda: now[0])
    memory.remember("a", "问题", "回答")
    now[0] = IDLE_TTL_S - 0.01
    assert memory.history("a")
    now[0] = IDLE_TTL_S
    assert memory.history("a") == []


def test_completed_turn_refreshes_idle_timeout():
    now = [0.0]
    memory = ConversationMemory(clock=lambda: now[0])
    memory.remember("a", "第一问", "第一答")
    now[0] = IDLE_TTL_S - 1
    memory.remember("a", "追问", "追答")
    now[0] = IDLE_TTL_S
    assert len(memory.history("a")) == 4
    now[0] = 2 * IDLE_TTL_S - 1
    assert memory.history("a") == []


def test_device_capacity_evicts_least_recently_completed_device():
    memory = ConversationMemory()
    for index in range(MAX_DEVICES):
        memory.remember(str(index), "问题", "回答")
    memory.remember("0", "新问题", "新回答")
    memory.remember("new", "问题", "回答")
    assert memory.history("1") == []
    assert memory.history("0")
    assert memory.history("new")
    assert len(memory._devices) == MAX_DEVICES


def test_empty_and_oversized_turns_are_not_retained():
    memory = ConversationMemory()
    for user, assistant in [("", "答"), ("问", "  "), ("长" * MAX_CHARS, "答")]:
        memory.remember("a", user, assistant)
    assert memory.history("a") == []
