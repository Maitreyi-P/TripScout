import json
import os
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from openai import AsyncOpenAI

from local_tools import get_weekends
from system_prompt import build_system_prompt

MODEL = os.environ.get("GROQ_MODEL") or "openai/gpt-oss-120b"
ROOT = Path(__file__).parent

WEEKENDS_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weekends",
        "description": "List the Friday-Sunday weekends (depart and return dates) in a given month.",
        "parameters": {
            "type": "object",
            "properties": {
                "year": {"type": "integer"},
                "month": {"type": "integer", "description": "1-12"},
            },
            "required": ["year", "month"],
        },
    },
}


def summarize(name: str, result: dict | list) -> str:
    if isinstance(result, dict) and "error" in result:
        return f"error: {result['error']}"
    if name == "search_flights":
        options = result["options"]
        best = options[0]
        stops = "nonstop" if best["stops"] == 0 else f"{best['stops']} stop(s)"
        return f"{len(options)} options, cheapest ${best['price_usd']} ({', '.join(best['airlines'])}, {stops})"
    if name == "get_typical_weather":
        return (
            f"{result['city']}: high {result['avg_high_f']}F / low {result['avg_low_f']}F, "
            f"{result['rainy_days']} rainy days"
        )
    if name == "get_weekends":
        return f"{len(result)} weekends: " + ", ".join(w["depart"] for w in result)
    return json.dumps(result)[:100]


async def run_tool(client: Client, name: str, args: dict) -> tuple[dict | list, bool]:
    if name == "get_weekends":
        try:
            return get_weekends(**args), False
        except Exception as e:
            return {"error": str(e)}, True
    result = await client.call_tool(name, args)
    text = "".join(block.text for block in result.content if hasattr(block, "text"))
    try:
        return json.loads(text), result.is_error
    except json.JSONDecodeError:
        return {"error": text}, True


async def run_agent(user_request: str) -> str:
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(ROOT)
    )
    llm = AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=os.environ["GROQ_API_KEY"])
    messages = [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": user_request},
    ]

    async with Client(server) as client:
        mcp_tools = (await client.list_tools()).tools
        tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": t.input_schema,
                },
            }
            for t in mcp_tools
        ] + [WEEKENDS_TOOL]

        while True:
            response = await llm.chat.completions.create(
                model=MODEL, max_tokens=4096, tools=tools, messages=messages
            )
            message = response.choices[0].message
            text = message.content or ""

            if not message.tool_calls:
                return text
            if text.strip():
                print(f"\n{text.strip()}\n")

            messages.append(
                {
                    "role": "assistant",
                    "content": message.content,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {"name": call.function.name, "arguments": call.function.arguments},
                        }
                        for call in message.tool_calls
                    ],
                }
            )

            for call in message.tool_calls:
                name = call.function.name
                try:
                    args = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                arg_str = ", ".join(f"{k}={v!r}" for k, v in args.items())
                print(f"→ {name}({arg_str})")
                result, _ = await run_tool(client, name, args)
                print(f"  ← {summarize(name, result)}")
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
                )
