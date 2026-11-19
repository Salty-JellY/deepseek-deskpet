"""探测 DeepSeek chat 的 function calling 结构（一次性，成本极低）。

结果写到 backend/checks/chat_probe.json（UTF-8），中文用 read 工具看，不在控制台打印。
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import settings  # noqa: E402

OUT = Path(__file__).resolve().parent / "chat_probe.json"

TOOL = {
    "type": "function",
    "function": {
        "name": "parse_intent",
        "description": "把用户的一句话解析成结构化意图",
        "parameters": {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": [
                        "todo_add", "todo_done", "todo_list", "alarm_set",
                        "query_weather", "query_schedule", "chitchat", "hermes_task", "control",
                    ],
                },
                "title": {"type": "string"},
                "when": {"type": "string", "description": "ISO8601 本地时间，无法确定则省略"},
                "repeat": {"type": "string", "enum": ["none", "daily", "weekly", "weekday"]},
                "target": {"type": "string"},
                "value": {"type": "string"},
                "reply": {"type": "string", "description": "给用户的口头确认语，20 字内"},
            },
            "required": ["intent"],
        },
    },
}


async def main() -> int:
    if not settings.deepseek_api_key:
        print("no key")
        return 2
    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}"}
    url = settings.deepseek_base_url + "/chat/completions"
    body = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "你是桌面时钟助手，把用户的话解析成结构化意图。现在是 2026-11-18 21:20（Asia/Shanghai）。"},
            {"role": "user", "content": "明天下午三点提醒我交数据库作业"},
        ],
        "tools": [TOOL],
        "tool_choice": "auto",
        "temperature": 0,
    }
    out = {"request": {k: v for k, v in body.items() if k != "tools"}}
    async with httpx.AsyncClient(timeout=60.0, headers=headers) as client:
        resp = await client.post(url, json=body)
        out["tool_call_status"] = resp.status_code
        if resp.status_code == 200:
            data = resp.json()
            out["raw"] = data
            choice = (data.get("choices") or [{}])[0]
            out["finish_reason"] = choice.get("finish_reason")
            msg = choice.get("message") or {}
            out["tool_calls"] = msg.get("tool_calls")
            out["content"] = msg.get("content")
        else:
            out["tool_call_error"] = resp.text[:500]

        # 备选：JSON mode（不带 tools）
        body2 = {
            "model": "deepseek-chat",
            "messages": body["messages"],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }
        resp2 = await client.post(url, json=body2)
        out["json_mode_status"] = resp2.status_code
        if resp2.status_code == 200:
            out["json_mode_content"] = (resp2.json().get("choices") or [{}])[0].get("message", {}).get("content")
        else:
            out["json_mode_error"] = resp2.text[:300]

    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("tool_call:", out.get("tool_call_status"), "json_mode:", out.get("json_mode_status"))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
