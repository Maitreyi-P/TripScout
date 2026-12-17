import argparse
import json
import logging

from dotenv import load_dotenv

load_dotenv()

from local_tools import get_weekends
from destinations import DESTINATIONS
from mcp_server.server import get_typical_weather, search_flights

logging.getLogger("httpx").setLevel(logging.WARNING)


def show(data):
    print(json.dumps(data, indent=2))


parser = argparse.ArgumentParser()
sub = parser.add_subparsers(dest="cmd", required=True)

p = sub.add_parser("flights")
p.add_argument("origin")
p.add_argument("destination")
p.add_argument("depart_date")
p.add_argument("return_date")
p.add_argument("--nonstop", action="store_true")

p = sub.add_parser("weather")
p.add_argument("airport", help="airport code, or 'all'")
p.add_argument("month", type=int)

p = sub.add_parser("weekends")
p.add_argument("year", type=int)
p.add_argument("month", type=int)

args = parser.parse_args()
if args.cmd == "flights":
    show(search_flights(args.origin, args.destination, args.depart_date, args.return_date, args.nonstop))
elif args.cmd == "weather":
    codes = list(DESTINATIONS) if args.airport.lower() == "all" else [args.airport]
    show([get_typical_weather(c, args.month) for c in codes])
else:
    show(get_weekends(args.year, args.month))
