import calendar
import hashlib
from datetime import date, datetime

import cache
import httpx
from destinations import DESTINATIONS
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
    if ret <= depart:
        return {"error": "return_date must be after depart_date."}

    origin, destination = origin.strip().upper(), destination.strip().upper()
    mode = cache.get_mode()
    key = f"{origin}_{destination}_{depart_date}_{return_date}_{'nonstop' if nonstop_only else 'any'}"
    if mode == "cached":
        return cache.load("flights", key) or cache.miss_error(
            f"{origin}-{destination} {depart_date} to {return_date}"
            + (" nonstop" if nonstop_only else "")
        )
    if mode != "live":
        return {"error": f"Unknown TRIPSCOUT_MODE '{mode}'. Use 'live' or 'cached'."}
    if depart < date.today():
        return {"error": "depart_date is in the past."}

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
        option_key = "|".join(
            [origin, destination, depart_date, return_date, ",".join(r.airlines)]
            + [f"{_fmt(f.departure)}>{_fmt(f.arrival)}" for f in r.flights]
            + [str(r.price)]
        )
        options.append(
            {
                "option_id": hashlib.sha1(option_key.encode()).hexdigest()[:10],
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
    result = {"options": options[:5]}
    cache.save("flights", key, {"origin": origin, "destination": destination, "depart_date": depart_date,
                                "return_date": return_date, "nonstop_only": nonstop_only}, result)
    return result


@server.tool()
def get_typical_weather(airport: str, month: int) -> dict:
    """Typical weather for a candidate destination airport in a month (1-12),
    based on that month last year. A rainy day has at least 1 mm of precipitation."""
    airport = airport.strip().upper()
    dest = DESTINATIONS.get(airport)
    if dest is None:
        return {"error": f"{airport} is not a candidate destination."}
    if not 1 <= month <= 12:
        return {"error": "month must be between 1 and 12."}

    mode = cache.get_mode()
    key = f"{airport}_{month:02d}"
    if mode == "cached":
        return cache.load("weather", key) or cache.miss_error(f"{airport} weather for month {month}")
    if mode != "live":
        return {"error": f"Unknown TRIPSCOUT_MODE '{mode}'. Use 'live' or 'cached'."}

    year = date.today().year - 1
    last_day = calendar.monthrange(year, month)[1]
    try:
        resp = httpx.get(
            "https://archive-api.open-meteo.com/v1/archive",
            params={
                "latitude": dest["lat"],
                "longitude": dest["lon"],
                "start_date": f"{year}-{month:02d}-01",
                "end_date": f"{year}-{month:02d}-{last_day:02d}",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
                "temperature_unit": "fahrenheit",
                "timezone": "auto",
            },
            timeout=15,
        )
        resp.raise_for_status()
        daily = resp.json()["daily"]
    except Exception as e:
        return {"error": f"Weather lookup failed: {e}"}

    highs = [t for t in daily["temperature_2m_max"] if t is not None]
    lows = [t for t in daily["temperature_2m_min"] if t is not None]
    if not highs or not lows:
        return {"error": f"No weather data for {airport} in {year}-{month:02d}."}
    rain = [p for p in daily["precipitation_sum"] if p is not None]
    result = {
        "airport": airport,
        "city": dest["city"],
        "month": month,
        "year_sampled": year,
        "avg_high_f": round(sum(highs) / len(highs), 1),
        "avg_low_f": round(sum(lows) / len(lows), 1),
        "rainy_days": sum(1 for p in rain if p >= 1.0),
        "days_sampled": len(highs),
    }
    cache.save("weather", key, {"airport": airport, "month": month}, result)
    return result


if __name__ == "__main__":
    server.run()
