from typing import Literal

from pydantic import BaseModel, Field, field_validator

from cache import booking_url

BOLD, DIM, RED, GREEN, CYAN, RESET = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[36m", "\033[0m"


class UnderstoodRequest(BaseModel):
    origin: str = Field(description="Airport code")
    dates: str
    budget_usd: int | None = None
    nonstop_required: bool = False


class Option(BaseModel):
    rank: int
    airport: str
    city: str
    depart_date: str = Field(description="YYYY-MM-DD as searched")
    return_date: str = Field(description="YYYY-MM-DD as searched")
    option_id: str = Field(description="Copy from search result")
    price_usd: int
    airlines: list[str]
    stops: int
    outbound_departure: str = Field(description="Copy from search result")
    weather_summary: str
    why: str


class Skipped(BaseModel):
    destination: str
    reason: str


class TripPlan(BaseModel):
    status: Literal["ok", "no_options", "refused"]
    message: str
    request: UnderstoodRequest | None = None
    options: list[Option] = Field(default_factory=list, max_length=3)
    skipped: list[Skipped] = Field(default_factory=list)
    itinerary: list[str] = Field(default_factory=list, description="3-5 ideas, top option only")

    @field_validator("itinerary")
    @classmethod
    def cap_itinerary(cls, items: list[str]) -> list[str]:
        return items[:5]


def _inline_refs(node, defs):
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline_refs(defs[node["$ref"].split("/")[-1]], defs)
        return {k: _inline_refs(v, defs) for k, v in node.items() if k not in ("$defs", "title")}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def strip_titles(node):
    if isinstance(node, dict):
        return {k: strip_titles(v) for k, v in node.items() if k != "title"}
    if isinstance(node, list):
        return [strip_titles(v) for v in node]
    return node


def tool_schema() -> dict:
    schema = TripPlan.model_json_schema()
    return {
        "type": "function",
        "function": {
            "name": "submit_plan",
            "description": "Submit the final plan. Call once to finish.",
            "parameters": _inline_refs(schema, schema.get("$defs", {})),
        },
    }


def render_plan(plan: TripPlan) -> None:
    colour = CYAN if plan.status == "ok" else RED
    print(f"\n{colour}{BOLD}TripScout [{plan.status}]{RESET}")
    print(plan.message)

    if plan.request:
        r = plan.request
        budget = f"${r.budget_usd}" if r.budget_usd is not None else "none"
        print(
            f"\n{DIM}Understood: from {r.origin}, {r.dates}, budget {budget}, "
            f"nonstop {'required' if r.nonstop_required else 'not required'}{RESET}"
        )

    for o in sorted(plan.options, key=lambda o: o.rank):
        stops = "nonstop" if o.stops == 0 else f"{o.stops} stop(s)"
        print(f"\n{BOLD}#{o.rank}  {o.city} ({o.airport}) - ${o.price_usd} round trip{RESET}")
        print(f"    {', '.join(o.airlines)} | {stops} | {o.depart_date} -> {o.return_date}")
        print(f"    Outbound departs {o.outbound_departure}")
        print(f"    Weather: {o.weather_summary}")
        print(f"    {o.why}")
        url = booking_url(o.option_id)
        if url:
            print(f"    Book on Google Flights: {url}")

    if plan.skipped:
        print(f"\n{BOLD}Skipped{RESET}")
        for s in plan.skipped:
            print(f"  - {s.destination}: {s.reason}")

    if plan.itinerary:
        print(f"\n{BOLD}Itinerary - suggestions, not verified{RESET}")
        for i, item in enumerate(plan.itinerary, 1):
            print(f"  {i}. {item}")
    print()
