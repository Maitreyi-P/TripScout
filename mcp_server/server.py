import hashlib
from datetime import date, datetime

from fast_flights import FlightQuery, FlightsNotFound, Passengers, create_query, get_flights
from mcp.server.mcpserver import MCPServer

server = MCPServer("tripscout-flights")


def _fmt(dt):
    y, m, d = dt.date
    h, mi = dt.time
    return f"{y:04d}-{m:02d}-{d:02d} {h:02d}:{mi:02d}"


@server.tool()
def search_flights(
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    nonstop_only: bool = False,
) -> dict:
    """Search round-trip economy flights for 1 adult. Dates are YYYY-MM-DD.
    Returns the 5 cheapest options (price_usd is the round-trip total)."""
    try:
        depart = datetime.strptime(depart_date, "%Y-%m-%d").date()
        ret = datetime.strptime(return_date, "%Y-%m-%d").date()
    except ValueError:
        return {"error": "Dates must be in YYYY-MM-DD format."}
    if depart < date.today():
        return {"error": "depart_date is in the past."}
    if ret <= depart:
        return {"error": "return_date must be after depart_date."}

    origin, destination = origin.strip().upper(), destination.strip().upper()
    try:
        query = create_query(
            flights=[
                FlightQuery(date=depart_date, from_airport=origin, to_airport=destination),
                FlightQuery(date=return_date, from_airport=destination, to_airport=origin),
            ],
            seat="economy",
            trip="round-trip",
            passengers=Passengers(adults=1),
            currency="USD",
            max_stops=0 if nonstop_only else None,
        )
        try:
            results = get_flights(query)
        except FlightsNotFound:
            raise
        except Exception:
            results = get_flights(query)
    except FlightsNotFound:
        return {"error": f"No flights found for {origin}-{destination}."}
    except Exception as e:
        return {"error": f"Flight search failed: {e}"}

    options = []
    for r in results:
        if not r.price or not r.flights:
            continue
        stops = len(r.flights) - 1
        if nonstop_only and stops > 0:
            continue
        first, last = r.flights[0], r.flights[-1]
        h, m = first.departure.time
        key = "|".join(
            [origin, destination, depart_date, return_date, ",".join(r.airlines)]
            + [f"{_fmt(f.departure)}>{_fmt(f.arrival)}" for f in r.flights]
            + [str(r.price)]
        )
        options.append(
            {
                "option_id": hashlib.sha1(key.encode()).hexdigest()[:10],
                "price_usd": r.price,
                "airlines": list(r.airlines),
                "stops": stops,
                "departure": _fmt(first.departure),
                "arrival": _fmt(last.arrival),
                "red_eye": (h, m) > (21, 0) or h < 5,
            }
        )
    options.sort(key=lambda o: o["price_usd"])
    if not options:
        return {"error": f"No flights found for {origin}-{destination}."}
    return {"options": options[:5]}


if __name__ == "__main__":
    server.run()
