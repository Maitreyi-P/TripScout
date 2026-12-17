from pydantic import ValidationError

from plan import TripPlan

MAX_SEARCHES = 8
MAX_STEPS = 15
ALLOWED_TOOLS = {"search_flights", "get_typical_weather", "get_weekends", "submit_plan"}

YELLOW, RESET = "\033[33m", "\033[0m"


def warn(message: str) -> None:
    print(f"{YELLOW}! guardrail: {message}{RESET}")


def fallback_plan(message: str) -> TripPlan:
    return TripPlan(status="no_options", message=message)


class Guardrails:
    def __init__(self):
        self.searches = 0
        self.failed_submissions = 0
        self.real_options: dict[str, dict] = {}

    def check_call(self, name: str) -> str | None:
        if name not in ALLOWED_TOOLS:
            warn(f"blocked call to unknown tool '{name}'")
            return f"Tool '{name}' is not available."
        if name == "search_flights":
            if self.searches >= MAX_SEARCHES:
                warn(f"search limit reached ({MAX_SEARCHES}); blocked a flight search")
                return f"Search limit of {MAX_SEARCHES} flight searches reached. Submit your plan with what you have."
            self.searches += 1
        return None

    def record_search(self, args: dict, result) -> None:
        if not isinstance(result, dict):
            return
        for option in result.get("options", []):
            self.real_options[option["option_id"]] = {
                **option,
                "airport": str(args.get("destination", "")).strip().upper(),
                "depart_date": args.get("depart_date"),
                "return_date": args.get("return_date"),
            }

    def validate_plan(self, plan: TripPlan) -> list[str]:
        problems = []
        if plan.status != "ok":
            if plan.options:
                problems.append("options must be empty unless status is 'ok'")
            if plan.itinerary:
                problems.append("itinerary must be empty unless status is 'ok'")
            return problems

        if not plan.options:
            problems.append("status 'ok' needs at least 1 option (use 'no_options' if nothing fits)")
        if sorted(o.rank for o in plan.options) != list(range(1, len(plan.options) + 1)):
            problems.append("option ranks must be 1, 2, 3 without gaps or repeats")
        if not 3 <= len(plan.itinerary) <= 5:
            problems.append("itinerary for the top option must have 3-5 items")
        if plan.request is None:
            problems.append("request (the understood request) is required when status is 'ok'")

        request = plan.request
        for o in plan.options:
            label = f"option {o.rank} ({o.airport})"
            real = self.real_options.get(o.option_id)
            if real is None:
                problems.append(f"{label}: option_id '{o.option_id}' is not in any search result")
                continue
            claimed = {
                "airport": o.airport.strip().upper(),
                "depart_date": o.depart_date,
                "return_date": o.return_date,
                "price_usd": o.price_usd,
                "stops": o.stops,
                "airlines": o.airlines,
                "departure": o.departure,
                "arrival": o.arrival,
            }
            for field, value in claimed.items():
                if value != real[field]:
                    problems.append(f"{label}: {field} is {value!r} but the search result says {real[field]!r}")
            if request and request.budget_usd is not None and real["price_usd"] > request.budget_usd:
                problems.append(f"{label}: ${real['price_usd']} is over the ${request.budget_usd} budget")
            if request and request.nonstop_required and real["stops"] > 0:
                problems.append(f"{label}: has {real['stops']} stop(s) but nonstop is required")
        return problems

    def check_plan(self, args: dict) -> tuple[TripPlan | None, list[str]]:
        try:
            plan = TripPlan.model_validate(args)
            problems = self.validate_plan(plan)
        except ValidationError as e:
            plan = None
            problems = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()]

        if not problems:
            return plan, []
        self.failed_submissions += 1
        if self.failed_submissions == 1:
            warn(f"plan rejected ({len(problems)} problem(s)); sending back for one fix")
            return None, problems
        warn("plan rejected again; showing a safe fallback instead")
        return fallback_plan("Could not produce a verified plan: " + "; ".join(problems[:3])), problems
