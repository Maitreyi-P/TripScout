from typing import Literal

from pydantic import BaseModel, Field

BOLD, DIM, RED, GREEN, CYAN, RESET = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[36m", "\033[0m"


class UnderstoodRequest(BaseModel):
    origin: str = Field(description="Origin airport code")
    dates: str = Field(description="Travel dates as understood, e.g. 2027-02-12 to 2027-02-14")
    budget_usd: int | None = Field(default=None, description="Round-trip flight budget in USD, if given")
    nonstop_required: bool = False


class Option(BaseModel):
    rank: int = Field(description="1 is the best option")
    airport: str
    city: str
    depart_date: str = Field(description="YYYY-MM-DD, as searched")
    return_date: str = Field(description="YYYY-MM-DD, as searched")
    option_id: str = Field(description="Copied exactly from a search_flights result")
    price_usd: int
    airlines: list[str]
    stops: int
    departure: str = Field(description="Outbound departure, copied from the search result")
    arrival: str = Field(description="Outbound arrival, copied from the search result")
    weather_summary: str = Field(description="One line, e.g. highs 80F, lows 67F, 5 rainy days")
    why: str = Field(description="One or two sentences on why it fits the user")


class Skipped(BaseModel):
    destination: str
    reason: str


class TripPlan(BaseModel):
    status: Literal["ok", "no_options", "refused"]
    message: str = Field(description="Short summary for the user")
    request: UnderstoodRequest | None = None
    options: list[Option] = Field(default_factory=list, max_length=3)
    skipped: list[Skipped] = Field(default_factory=list)
    itinerary: list[str] = Field(
        default_factory=list, max_length=5, description="3-5 ideas for the top-ranked option only"
    )


def _inline_refs(node, defs):
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline_refs(defs[node["$ref"].split("/")[-1]], defs)
        return {k: _inline_refs(v, defs) for k, v in node.items() if k != "$defs"}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def tool_schema() -> dict:
    schema = TripPlan.model_json_schema()
    return {
        "type": "function",
        "function": {
            "name": "submit_plan",
            "description": "Submit the final trip plan. Call this exactly once to finish.",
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
        print(f"    Outbound {o.departure} -> {o.arrival}")
        print(f"    Weather: {o.weather_summary}")
        print(f"    {o.why}")

    if plan.skipped:
        print(f"\n{BOLD}Skipped{RESET}")
        for s in plan.skipped:
            print(f"  - {s.destination}: {s.reason}")

    if plan.itinerary:
        print(f"\n{BOLD}Itinerary - suggestions, not verified{RESET}")
        for i, item in enumerate(plan.itinerary, 1):
            print(f"  {i}. {item}")
    print()
