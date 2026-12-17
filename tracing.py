import json
from datetime import datetime
from pathlib import Path

TRACE_DIR = Path(__file__).parent / "traces"


class Tracer:
    def __init__(self):
        TRACE_DIR.mkdir(exist_ok=True)
        self.path = TRACE_DIR / f"run-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.jsonl"

    def log(self, event: str, **data) -> None:
        line = {"ts": datetime.now().isoformat(timespec="seconds"), "event": event, **data}
        with self.path.open("a") as f:
            f.write(json.dumps(line, default=str) + "\n")
