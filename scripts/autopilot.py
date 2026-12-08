"""Автопилот: раз в сутки в 07:00 пересобирает день без участия человека.

Запуск: python3 scripts/autopilot.py
Работает, пока живёт песочница. Лог — out/autopilot.log.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lidogen.rebuild import rebuild  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "data" / "autopilot-state.json"
LOG = ROOT / "out" / "autopilot.log"
HOUR = 7
CHECK_EVERY = 300  # секунд


def log(message: str) -> None:
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M} — {message}"
    print(line, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def once(force: bool = False) -> None:
    now = dt.datetime.now()
    today = now.date().isoformat()
    state = load_state()
    if not force and (now.hour < HOUR or state.get("last_run") == today):
        return
    result = rebuild(now.date())
    state["last_run"] = today
    state["last_result"] = result
    save_state(state)
    log(f"пересобрал день: {result}")


if __name__ == "__main__":
    force = "--now" in sys.argv
    log(f"автопилот запущен, ежедневно в {HOUR:02d}:00" + (" (принудительный прогон)" if force else ""))
    once(force=True)
    while True:
        time.sleep(CHECK_EVERY)
        once()
