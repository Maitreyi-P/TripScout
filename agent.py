import asyncio
import json
import math
import os
import re
import sys
import time
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from openai import APIConnectionError, AsyncOpenAI, BadRequestError, InternalServerError, RateLimitError

from local_tools import get_weekends
from cache import get_mode
from events import emit
from guardrails import MAX_STEPS, Guardrails, fallback_plan, warn
from plan import TripPlan, strip_titles, tool_schema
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
        return f"high {result['avg_high_f']}F / low {result['avg_low_f']}F, {result['rainy_days']} rainy days"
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


MAX_WAIT = 120


class Stats:
    def __init__(self):
        self.prompt = self.completion = self.calls = 0
        self.waited = 0.0


def retry_wait(error: RateLimitError) -> float:
    header = error.response.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    match = re.search(r"try again in ([\dhms.]+)", str(error))
    if match:
        units = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
        total = sum(float(v) * units[u] for v, u in re.findall(r"([\d.]+)(ms|h|m|s)", match.group(1)))
        if total:
            return total
    return 10.0


async def chat(llm: AsyncOpenAI, stats: Stats, **kwargs):
    for attempt in range(5):
        try:
            response = await llm.chat.completions.create(**kwargs)
        except RateLimitError as e:
            wait = math.ceil(retry_wait(e)) + 1
            if attempt == 4 or wait > MAX_WAIT:
                raise RuntimeError(f"Groq rate limit reached (needs a {wait}s wait). Try again later.") from e
            emit("wait", f"Waiting for Groq rate limit ({wait}s)...")
        except (APIConnectionError, InternalServerError):
            if attempt >= 2:
                raise
            wait = 2
            emit("wait", f"Groq connection problem, retrying ({wait}s)...")
        else:
            stats.calls += 1
            if response.usage:
                stats.prompt += response.usage.prompt_tokens
                stats.completion += response.usage.completion_tokens
            return response
        await asyncio.sleep(wait)
        stats.waited += wait


async def run_agent(user_request: str, tracer: Tracer | None = None) -> TripPlan:
    tracer = tracer or Tracer()
    stats = Stats()
    started = time.monotonic()
    tracer.log("run_start", request=user_request, mode=get_mode(), model=MODEL)
    try:
        plan = await _run(user_request, tracer, stats)
    except ExceptionGroup as group:
        error = group
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        raise error from None
    elapsed = time.monotonic() - started
    summary = (
        f"Tokens: {stats.prompt:,} prompt + {stats.completion:,} completion = {stats.prompt + stats.completion:,} "
        f"| Model calls: {stats.calls} | Time: {elapsed:.0f}s (rate-limit waits: {stats.waited:.0f}s)"
    )
    tracer.log("final_plan", plan=plan.model_dump())
    tracer.log("run_stats", prompt_tokens=stats.prompt, completion_tokens=stats.completion,
               model_calls=stats.calls, seconds=round(elapsed, 1), waited=round(stats.waited, 1))
    emit("stats", summary)
    emit("trace", str(tracer.path.relative_to(ROOT)))
    return plan


async def _run(user_request: str, tracer: Tracer, stats: Stats) -> TripPlan:
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=str(ROOT),
        env={"TRIPSCOUT_MODE": get_mode()},
    )
    llm = AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=os.environ["GROQ_API_KEY"], max_retries=0)
    guard = Guardrails()
    nudged = False
    tool_errors = 0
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
                    "parameters": strip_titles(t.input_schema),
                },
            }
            for t in mcp_tools
        ] + [WEEKENDS_TOOL, tool_schema()]

        for step in range(1, MAX_STEPS + 1):
            extra = {}
            if step == MAX_STEPS:
                warn(f"step {step}/{MAX_STEPS}: forcing the agent to submit its plan")
                extra["tool_choice"] = {"type": "function", "function": {"name": "submit_plan"}}

            try:
                response = await chat(
                    llm, stats, model=MODEL, max_tokens=4096, tools=tools, messages=messages, **extra
                )
            except BadRequestError as e:
                if "tool call validation failed" not in str(e) and "Parsing failed" not in str(e):
                    raise
                tool_errors += 1
                if tool_errors > 2:
                    warn("the model keeps producing invalid tool calls; giving up")
                    return fallback_plan("The model kept producing invalid tool calls.")
                detail = str(e)[str(e).find("errors:"):][:300] if "errors:" in str(e) else str(e)[:300]
                if "Parsing failed" in str(e):
                    detail = "the output could not be parsed"
                warn(f"Groq rejected a tool call ({detail}); asking the model to fix it")
                messages.append(
                    {"role": "user", "content": f"Your last tool call was invalid ({detail}). Call it again so it matches the tool schema exactly."}
                )
                continue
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

            tool_calls = [c for c in message.tool_calls if c.function.name != "submit_plan"]
            submit_calls = [c for c in message.tool_calls if c.function.name == "submit_plan"]

            pending = []
            for call in tool_calls:
                name, args = call.function.name, parse_args(call.function.arguments)
                blocked = guard.check_call(name)
                emit("call", f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})")
                pending.append((call, name, args, blocked))

            async def execute(name, args, blocked):
                return {"error": blocked} if blocked else (await run_tool(client, name, args))[0]

            results = await asyncio.gather(*(execute(n, a, b) for _, n, a, b in pending))
            for (call, name, args, blocked), result in zip(pending, results):
                if name == "search_flights" and not blocked:
                    guard.record_search(args, result)
                emit("result", summarize(name, result))
                tracer.log("tool_call", step=step, name=name, args=args, result=result, blocked=bool(blocked))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})

            for call in submit_calls:
                args = parse_args(call.function.arguments)
                emit("call", f"submit_plan(status={args.get('status')!r}, {len(args.get('options') or [])} option(s))")
                plan, problems = guard.check_plan(args)
                tracer.log("tool_call", step=step, name="submit_plan", args=args,
                           result={"accepted": not problems, "problems": problems})
                if plan:
                    emit("result", "plan accepted" if not problems else "plan rejected twice")
                    return plan
                emit("result", f"plan rejected: {len(problems)} problem(s)")
                result = {
                    "error": "Plan rejected. Fix these problems and call submit_plan once more.",
                    "problems": problems,
                }
                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})

    warn(f"step limit of {MAX_STEPS} reached without a valid plan")
    return fallback_plan(f"Stopped after {MAX_STEPS} steps without a verified plan.")
