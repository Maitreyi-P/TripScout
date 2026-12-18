import asyncio
import html
import os
from datetime import datetime

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

import events
from agent import MODEL, run_agent
from cache import MODES, booking_url, get_mode
from guardrails import MAX_SEARCHES, MAX_STEPS

st.set_page_config(page_title="TripScout", page_icon="🧭", layout="centered")

EXAMPLES = {
    "Weekend, nonstop": "Weekend trip from Chicago Feb 12-14 2027 under $450, nonstop",
    "Warm getaway": "Weekend getaway from Chicago, March 5-7 2027, under $500. I want warm weather.",
    "Vague dates": "I want a weekend in March from Chicago, flights under $500.",
}

CSS = """
<style>
@import url("https://fonts.googleapis.com/css2?family=Sorts+Mill+Goudy&family=Open+Sans:wght@400;500;600&display=swap");
html, body, .stApp, p, li, label, button, textarea {font-family: "Open Sans", sans-serif;}
[data-testid="stIconMaterial"], .material-icons {font-family: "Material Symbols Rounded" !important;}
h1, h2, h3, h4, .city {font-family: "Sorts Mill Goudy", Georgia, serif !important; font-weight: 400 !important;}
#MainMenu, footer {visibility: hidden;}
.stApp {background: url("app/static/background.webp") center / cover fixed no-repeat;}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stMainBlockContainer"] {background: rgba(253,248,239,.9); backdrop-filter: blur(6px); border-radius: 20px;
       margin-top: 24px; margin-bottom: 24px; padding: 32px 36px; box-shadow: 0 10px 40px rgba(0,0,0,.25);}
[data-testid="stSidebar"] {background: #f6efe2; border-right: 1px solid rgba(20,184,166,.35);}
[data-testid="stTextArea"] textarea {background: #ffffff; border: 1px solid rgba(20,184,166,.45); color: #12312d;}
[data-testid="stTextArea"] textarea:focus {border-color: #2dd4bf; box-shadow: 0 0 0 2px rgba(45,212,191,.3);}
[data-testid="stBaseButton-secondary"] {background: rgba(20,184,166,.12); border: 1px solid rgba(20,184,166,.5); color: #115e59;}
[data-testid="stBaseButton-secondary"]:hover {background: rgba(20,184,166,.25); border-color: #2dd4bf; color: #0f766e;}
[data-testid="stBaseButton-primary"] {background: linear-gradient(135deg, #115e59, #14b8a6); border: none; color: #fff; font-weight: 600;}
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primary"] span {color: #fff !important;}
[data-testid="stBaseButton-primary"]:hover {filter: brightness(1.12);}
[data-testid="stStatusWidget"], [data-testid="stExpander"], [data-testid="stStatus"] {border: 1px solid rgba(20,184,166,.35) !important; background: #ffffff; border-radius: 12px;}
.hero {text-align: center; background: linear-gradient(135deg, #115e59 0%, #0f766e 50%, #14b8a6 100%); color: #fff; border-radius: 18px;
       padding: 28px 30px; margin-bottom: 18px; box-shadow: 0 8px 30px rgba(15,118,110,.45);}
.hero h1 {margin: 0; font-size: 3rem; letter-spacing: 2px; color: #fff; padding: 0;}
.hero p {margin: 6px 0 0; opacity: .92; font-size: 1.05rem;}
.card {background: #ffffff; border: 1px solid rgba(20,184,166,.35); border-left: 4px solid #14b8a6; border-radius: 14px;
       padding: 16px 18px; margin: 12px 0;}
.opt {display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap;}
.rank {background: linear-gradient(135deg, #115e59, #14b8a6); color: #fff; font-weight: 700; border-radius: 10px;
       min-width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; font-size: 1.1rem;}
.opt .main {flex: 1; min-width: 220px;}
.city {font-size: 1.5rem; font-weight: 700;}
.code {font-size: .8rem; font-weight: 600; color: #0f766e; border: 1px solid rgba(45,212,191,.55); border-radius: 6px;
       padding: 1px 6px; margin-left: 6px; vertical-align: middle;}
.meta {opacity: .85; margin-top: 4px;}
.wx {margin-top: 8px;}
.why {margin-top: 8px; font-style: italic; opacity: .9;}
.price {text-align: right; font-size: 2rem; font-weight: 800; line-height: 1; color: #ea580c;}
.price span {display: block; font-size: .75rem; font-weight: 500; color: #12312d; opacity: .65; margin-top: 4px;}
.pill {display: inline-block; border-radius: 999px; padding: 2px 10px; font-size: .78rem; font-weight: 600; margin-right: 6px;}
.p-good {background: rgba(34,197,94,.18); color: #15803d;}
.p-stop {background: rgba(245,158,11,.2); color: #b45309;}
.badge {display: inline-block; border-radius: 999px; padding: 4px 14px; font-weight: 700; font-size: .9rem;}
.b-ok {background: rgba(34,197,94,.18); color: #15803d;}
.b-warn {background: rgba(245,158,11,.2); color: #b45309;}
.b-bad {background: rgba(239,68,68,.18); color: #b91c1c;}
.msg {font-size: 1.1rem; margin: 10px 0 6px;}
.chip {display: inline-block; background: rgba(20,184,166,.2); color: #0f766e; border: 1px solid rgba(20,184,166,.4);
       border-radius: 8px; padding: 3px 10px; font-size: .82rem; margin: 2px 6px 2px 0;}
.itin h4 {margin: 0 0 4px; color: #0f766e;}
.itin .note {display: inline-block; background: rgba(245,158,11,.2); color: #b45309; border-radius: 6px;
             padding: 1px 8px; font-size: .78rem; font-weight: 600; margin-bottom: 8px;}
.itin li {margin: 4px 0;}
.evlog {font-size: .9rem;}
.ev {display: flex; gap: 8px; padding: 5px 10px; border-radius: 8px; margin: 3px 0; align-items: baseline;}
.ev-call {background: rgba(20,184,166,.18); color: #115e59; font-family: ui-monospace, Menlo, monospace; font-size: .82rem;}
.ev-result {background: rgba(34,197,94,.12); margin-left: 22px;}
.ev-bad {background: rgba(239,68,68,.16); margin-left: 22px;}
.ev-guardrail {background: rgba(245,158,11,.22); font-weight: 600;}
.ev-text {opacity: .75; font-style: italic;}
.ev-wait {background: rgba(245,158,11,.14); font-weight: 600;}
.book {display: inline-block; margin-top: 10px; background: linear-gradient(135deg, #115e59, #14b8a6); color: #fff !important;
       text-decoration: none; border-radius: 8px; padding: 6px 14px; font-size: .85rem; font-weight: 600;}
</style>
"""

ICONS = {"call": "🔧", "result": "↳", "bad": "✕", "guardrail": "⚠️", "text": "💬", "wait": "⏳"}
BADGES = {
    "ok": ("Trips found", "ok"),
    "no_options": ("No matching trips", "warn"),
    "refused": ("Can't help with that", "bad"),
}


def esc(value) -> str:
    return html.escape(str(value))


def pretty_date(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%a %b %d").replace(" 0", " ")
    except ValueError:
        return value


def events_html(log: list) -> str:
    rows = []
    for kind, text in log:
        if kind in ("trace", "stats"):
            continue
        if kind == "result" and (text.startswith("error") or "rejected" in text):
            kind = "bad"
        css = "result" if kind == "result" else kind
        rows.append(f'<div class="ev ev-{css}"><span>{ICONS[kind]}</span><span>{esc(text)}</span></div>')
    return f'<div class="evlog">{"".join(rows)}</div>'


def book_link(option_id: str) -> str:
    url = booking_url(option_id)
    if not url or not url.startswith("https://www.google.com/travel/flights"):
        return ""
    return f'<a class="book" href="{esc(url)}" target="_blank" rel="noopener noreferrer">Book on Google Flights ↗</a>'


def show_plan(plan) -> None:
    label, tone = BADGES[plan.status]
    st.markdown(
        f'<span class="badge b-{tone}">{label}</span><div class="msg">{esc(plan.message)}</div>',
        unsafe_allow_html=True,
    )
    if plan.request:
        r = plan.request
        chips = [f"From {r.origin}", r.dates, f"Budget ${r.budget_usd}" if r.budget_usd is not None else "No budget",
                 "Nonstop only" if r.nonstop_required else "Stops OK"]
        st.markdown("".join(f'<span class="chip">{esc(c)}</span>' for c in chips), unsafe_allow_html=True)

    for o in sorted(plan.options, key=lambda o: o.rank):
        stops = '<span class="pill p-good">Nonstop</span>' if o.stops == 0 else f'<span class="pill p-stop">{o.stops} stop(s)</span>'
        st.markdown(
            f"""<div class="card opt">
              <div class="rank">#{o.rank}</div>
              <div class="main">
                <div class="city">{esc(o.city)}<span class="code">{esc(o.airport)}</span></div>
                <div class="meta">{stops}{esc(', '.join(o.airlines))}</div>
                <div class="meta">{esc(pretty_date(o.depart_date))} → {esc(pretty_date(o.return_date))}
                  · outbound departs {esc(o.outbound_departure.split(' ')[-1])}</div>
                <div class="wx">🌤 {esc(o.weather_summary)}</div>
                <div class="why">{esc(o.why)}</div>
                {book_link(o.option_id)}
              </div>
              <div class="price">${o.price_usd}<span>round trip</span></div>
            </div>""",
            unsafe_allow_html=True,
        )

    if plan.skipped:
        with st.expander(f"Skipped ({len(plan.skipped)})"):
            st.markdown(
                "".join(f"<div class='meta'><b>{esc(s.destination)}</b> — {esc(s.reason)}</div>" for s in plan.skipped),
                unsafe_allow_html=True,
            )
    if plan.itinerary:
        items = "".join(f"<li>{esc(i)}</li>" for i in plan.itinerary)
        st.markdown(
            f'<div class="card itin"><h4>Itinerary</h4><span class="note">Suggestions, not verified</span>'
            f"<ol>{items}</ol></div>",
            unsafe_allow_html=True,
        )


st.markdown(CSS, unsafe_allow_html=True)
st.markdown(
    '<div class="hero"><h1>TripScout</h1>'
    "<p>Cheap weekend trips, checked against real flight prices and weather.</p></div>",
    unsafe_allow_html=True,
)

with st.sidebar:
    st.markdown("### TripScout")
    st.markdown(f"**Mode** `{get_mode()}`")
    st.markdown(f"**Model** `{MODEL}`")
    st.caption(f"Limits: {MAX_SEARCHES} flight searches, {MAX_STEPS} agent steps per request. No booking tools.")
    if get_mode() == "cached":
        st.caption("Cached mode replays saved flight and weather data. Unsearched routes return a cache miss.")
    if st.session_state.get("trace"):
        st.caption(f"Last trace: `{st.session_state.trace}`")

if not os.environ.get("GROQ_API_KEY"):
    st.error("GROQ_API_KEY is not set. Copy .env.example to .env, add your key and restart the app.")
    st.stop()
if get_mode() not in MODES:
    st.error(f"TRIPSCOUT_MODE must be 'live' or 'cached', not '{get_mode()}'.")
    st.stop()

st.session_state.setdefault("request", "")
st.session_state.setdefault("events", [])
st.session_state.setdefault("plan", None)


def pick_example(text: str) -> None:
    st.session_state.request = text


request = st.text_area("Where do you want to go?", key="request", height=90,
                       placeholder="e.g. Weekend trip from Chicago Feb 12-14 2027 under $450, nonstop")
cols = st.columns(len(EXAMPLES))
for col, (label, text) in zip(cols, EXAMPLES.items()):
    col.button(label, on_click=pick_example, args=(text,), use_container_width=True)
clicked = st.button("Find trips", type="primary", use_container_width=True, disabled=not request.strip())

if clicked:
    log: list = []
    st.session_state.events, st.session_state.plan, st.session_state.stats = log, None, ""
    with st.status("Agent working...", expanded=True) as status:
        box = st.empty()

        def on_event(kind: str, text: str) -> None:
            log.append((kind, text))
            if kind == "trace":
                st.session_state.trace = text
            elif kind == "stats":
                st.session_state.stats = text
            box.markdown(events_html(log), unsafe_allow_html=True)

        try:
            with events.listening(on_event):
                st.session_state.plan = asyncio.run(run_agent(request.strip()))
            status.update(label="Done", state="complete", expanded=False)
        except Exception as e:
            status.update(label="Something went wrong", state="error")
            st.error(f"{type(e).__name__}: {e}")
elif st.session_state.events:
    with st.expander("Agent activity"):
        st.markdown(events_html(st.session_state.events), unsafe_allow_html=True)

if st.session_state.plan:
    st.divider()
    show_plan(st.session_state.plan)
    if st.session_state.get("stats"):
        st.caption(st.session_state.stats)
