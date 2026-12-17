import json
import os
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from openai import AsyncOpenAI

from local_tools import get_weekends
from cache import get_mode
from events import emit
from guardrails import MAX_STEPS, Guardrails, fallback_plan, warn
from plan import TripPlan, tool_schema
from system_prompt import build_system_prompt
from tracing import Tracer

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
    try:
        result = await client.call_tool(name, args)
    except Exception as e:
        return {"error": f"Tool call failed: {e}"}, True
    text = "".join(block.text for block in result.content if hasattr(block, "text"))
    try:
        return json.loads(text), result.is_error
    except json.JSONDecodeError:
        return {"error": text}, True


def parse_args(raw: str | None) -> dict:
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return args if isinstance(args, dict) else {}


async def run_agent(user_request: str, tracer: Tracer | None = None) -> TripPlan:
    tracer = tracer or Tracer()
    tracer.log("run_start", request=user_request, mode=get_mode(), model=MODEL)
    plan = await _run(user_request, tracer)
    tracer.log("final_plan", plan=plan.model_dump())
    emit("trace", str(tracer.path.relative_to(ROOT)))
    return plan


async def _run(user_request: str, tracer: Tracer) -> TripPlan:
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=str(ROOT),
        env={"TRIPSCOUT_MODE": get_mode()},
    )
    llm = AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=os.environ["GROQ_API_KEY"])
    guard = Guardrails()
    nudged = False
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
        ] + [WEEKENDS_TOOL, tool_schema()]

        for step in range(1, MAX_STEPS + 1):
            extra = {}
            if step == MAX_STEPS:
                warn(f"step {step}/{MAX_STEPS}: forcing the agent to submit its plan")
                extra["tool_choice"] = {"type": "function", "function": {"name": "submit_plan"}}

            response = await llm.chat.completions.create(
                model=MODEL, max_tokens=4096, tools=tools, messages=messages, **extra
            )
            message = response.choices[0].message
            text = message.content or ""

            if not message.tool_calls:
                if nudged:
                    warn("agent replied with text again; giving up")
                    return fallback_plan("The agent did not submit a plan.")
                nudged = True
                warn("agent replied with text instead of submit_plan; asking it to submit")
                messages.append({"role": "assistant", "content": text or "(no reply)"})
                messages.append(
                    {"role": "user", "content": "Finish by calling the submit_plan tool. Do not reply with plain text."}
                )
                continue

            if text.strip():
                emit("text", text.strip())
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

            calls = sorted(message.tool_calls, key=lambda c: c.function.name == "submit_plan")
            for call in calls:
                name = call.function.name
                args = parse_args(call.function.arguments)
                blocked = guard.check_call(name)

                if name == "submit_plan" and not blocked:
                    emit("call", f"submit_plan(status={args.get('status')!r}, {len(args.get('options') or [])} option(s))")
                    plan, problems = guard.check_plan(args)
                    tracer.log("tool_call", step=step, name=name, args=args,
                               result={"accepted": not problems, "problems": problems})
                    if plan:
                        emit("result", "plan accepted" if not problems else "plan rejected twice")
                        return plan
                    emit("result", f"plan rejected: {len(problems)} problem(s)")
                    result = {
                        "error": "Plan rejected. Fix these problems and call submit_plan once more.",
                        "problems": problems,
                    }
                else:
                    arg_str = ", ".join(f"{k}={v!r}" for k, v in args.items())
                    emit("call", f"{name}({arg_str})")
                    if blocked:
                        result = {"error": blocked}
                    else:
                        result, _ = await run_tool(client, name, args)
                        if name == "search_flights":
                            guard.record_search(args, result)
                    emit("result", summarize(name, result))
                    tracer.log("tool_call", step=step, name=name, args=args, result=result, blocked=bool(blocked))

                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})

    warn(f"step limit of {MAX_STEPS} reached without a valid plan")
    return fallback_plan(f"Stopped after {MAX_STEPS} steps without a verified plan.")
