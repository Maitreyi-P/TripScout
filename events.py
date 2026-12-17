from contextlib import contextmanager
from contextvars import ContextVar

_listener: ContextVar = ContextVar("listener", default=None)

YELLOW, DIM, RESET = "\033[33m", "\033[2m", "\033[0m"

FORMATS = {
    "text": lambda t: f"\n{t}\n",
    "call": lambda t: f"→ {t}",
    "result": lambda t: f"  ← {t}",
    "guardrail": lambda t: f"{YELLOW}! guardrail: {t}{RESET}",
    "wait": lambda t: f"{YELLOW}{t}{RESET}",
    "stats": lambda t: f"{DIM}{t}{RESET}",
    "trace": lambda t: f"{DIM}Trace: {t}{RESET}",
}


def emit(kind: str, text: str) -> None:
    callback = _listener.get()
    if callback:
        callback(kind, text)
    else:
        print(FORMATS[kind](text))


@contextmanager
def listening(callback):
    token = _listener.set(callback)
    try:
        yield
    finally:
        _listener.reset(token)
