"""真实 Flash 冒烟验证：4 次模型调用，公开合成题目，不碰业务库/设备/ASR/TTS。

需已有 DESKPET_DEEPSEEK_KEY（可来自 backend/.env），会产生少量模型费用。
仅打印最终回答与耗时，绝不打印密钥或 reasoning_content。
"""
import asyncio
import logging
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import llm
from app.config import settings
from app.conversation import ConversationMemory


async def main():
    if settings.deepseek_model != "deepseek-flash":
        raise RuntimeError("This check only permits deepseek-flash")
    started = time.monotonic()
    intent = await llm.parse_intent("帮我写一段Python代码，计算列表的平均值，并解释空列表怎么处理")
    print(f"complex_question_route={intent.intent}", flush=True)
    assert intent.intent == "chitchat", "Knowledge/code questions must reach the model answer path"
    todo = await llm.parse_intent("记一下买牛奶")
    calls = todo.raw.get("calls", [])
    print(f"todo_route={todo.intent} calls={calls}", flush=True)
    assert len(calls) == 1 and calls[0]["name"] == "todo_add" and "牛奶" in calls[0]["arguments"]["title"]

    memory = ConversationMemory()
    question = "我的书架第一层比第二层多3本书，两层一共15本。两层分别有几本？"
    first = await llm.answer(question)
    print("first_final_answer=" + first, flush=True)
    assert ("9" in first or "九" in first) and ("6" in first or "六" in first)
    memory.remember("smoke", question, first)
    second = await llm.answer("如果把第一层的两本挪到第二层，现在两层分别有几本？", history=memory.history("smoke"))
    print("followup_final_answer=" + second, flush=True)
    assert ("7" in second or "七" in second) and ("8" in second or "八" in second)
    assert max(len(first), len(second)) <= 400
    print(f"PASS: model={settings.deepseek_model} model_calls=4 elapsed_s={time.monotonic() - started:.2f}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(main())
