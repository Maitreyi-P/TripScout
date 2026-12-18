# TripScout

An AI agent that finds cheap weekend trips. Describe a trip, for example *"Weekend trip from Chicago Feb 12-14 2027 under $450, nonstop"*. It returns up to 3 ranked destinations with flight details, round-trip price, typical weather and why each fits. It also lists the destinations it skipped, and gives a short itinerary for the top pick, labeled as unverified suggestions.

![TripScout](static/App-ss.png)

## Tools used

- **Python**, with a command-line app and a Streamlit UI
- **Groq** (`openai/gpt-oss-120b`) through the `openai` package, using tool calling
- **MCP server** (stdio) exposing `search_flights` ([fast-flights](https://pypi.org/project/fast-flights/)) and `get_typical_weather` ([Open-Meteo](https://open-meteo.com/) historical API)
- **Pydantic** for the structured final plan

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then add your GROQ_API_KEY
```

Run it:

```bash
streamlit run app.py                                              # web UI
python main.py "Weekend trip from Chicago Feb 12-14 2027 under $450, nonstop"   # CLI
```

`TRIPSCOUT_MODE=live` (default) fetches data and caches it in `cache/`. `cached` only reads the cache, with no network for flight or weather data.

## How it works

1. The agent reads your request and picks 4-6 candidate cities from a fixed list. Your preferences in `preferences.md` go straight into the prompt.
2. It calls the flight and weather tools through the MCP server. Calls in one turn run in parallel.
3. It finishes by calling `submit_plan` with a structured plan.
4. Guardrails in code check the plan before it is shown:
   - Travel requests only.
   - At most 8 flight searches and 15 steps per request.
   - Every flight must match a real search result.
   - Every flight must be under budget, and nonstop if you asked for that.
   - There is no booking tool, only a Google Flights link.
5. Every run writes a trace to `traces/`. `python eval/run_eval.py` scores 10 test requests and writes `eval/results.md`.
