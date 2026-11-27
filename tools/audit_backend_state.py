"""Isolated audit of backend correctness; no real DB, device or model calls."""
import asyncio
import gc
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile


async def audit():
    from app import alarms, db, llm, pipeline, protocol, todos, ws as audio
    from app.hub import hub

    db.init_db()
    pushed = []

    async def collect(device, message):
        pushed.append(message)
        return True

    hub.send_control = collect
    device = "isolated-audit"
    first = todos.add(device, "交数据库报告")
    result = pipeline.UtteranceResult()
    reply = await pipeline._dispatch(device, llm.Intent("todo_done", title="买牛奶"), result)
    wrong = todos.get(device, first["id"])["done"] == 1
    print(f"unmatched_completion: unrelated_todo_marked_done={wrong}")
    print("completion_reply:", reply)

    before = len(todos.list_all(device))
    intent = llm.Intent("alarm_set", title="起床", repeat="daily",
                        when=datetime(2026, 11, 22, 7, tzinfo=timezone(timedelta(hours=8))))
    await pipeline._dispatch(device, intent, pipeline.UtteranceResult())
    print(f"alarm_set: added_todos={len(todos.list_all(device)) - before} alarms={len(alarms.list_items(device))}")

    for i in range(8):
        todos.add("count-audit", f"事项{i}")
    count_reply = await pipeline._dispatch("count-audit", llm.Intent("todo_list"), pipeline.UtteranceResult())
    print(f"spoken_count: actual={todos.count_open('count-audit')} reply={count_reply}")

    session = audio.AudioSession("session-audit", "test", 3)
    gate = asyncio.Event()
    started = []

    async def hold_pipeline(ws, utterance):
        started.append(utterance)
        await gate.wait()

    audio._run_pipeline = hold_pipeline
    await audio._handle_json(None, session, {"type": "listen", "state": "start", "mode": "manual"})
    session.add_packet(b"fake-opus")
    await audio._handle_json(None, session, {"type": "listen", "state": "stop"})
    await audio._handle_json(None, session, {"type": "listen", "state": "stop"})
    await asyncio.sleep(0)
    tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    print(f"duplicate_stop: active_pipeline_tasks={len(started)} same_session={len(started) == 2 and started[0] is started[1]}")
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    # A complete connection which disconnects immediately after stop.
    started.clear()

    class Socket:
        query_params = {"device_id": "disconnect-audit"}
        headers = {}
        messages = [
            {"text": '{"type":"listen","state":"start","mode":"manual"}'},
            {"bytes": protocol.build_audio_frame(b"fake-opus")},
            {"text": '{"type":"listen","state":"stop"}'},
            {"type": "websocket.disconnect"},
        ]

        async def accept(self): pass
        async def send_json(self, data): pass
        async def receive_text(self):
            return '{"type":"hello","version":3,"transport":"websocket","audio_params":{}}'
        async def receive(self): return self.messages.pop(0)

    await audio.handle_audio(Socket())
    await asyncio.sleep(0)
    remaining = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    print(f"after_disconnect: active_pipeline_tasks={len(remaining)}")
    for task in remaining:
        task.cancel()
    await asyncio.gather(*remaining, return_exceptions=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="deskpet-backend-audit-") as directory:
        os.environ["DESKPET_DB_PATH"] = str(Path(directory) / "audit.db")
        os.environ["DESKPET_DEEPSEEK_KEY"] = ""
        os.environ["DESKPET_DEVICE_TOKEN"] = ""
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        asyncio.run(audit())
        # Existing data helpers use sqlite's transaction context without close;
        # collect unreachable connections before Windows removes the temp DB.
        gc.collect()


if __name__ == "__main__":
    main()
