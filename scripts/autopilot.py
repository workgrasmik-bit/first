"""Автопилот: держит день в порядке без участия человека.

Раз в сутки в 07:00 пересобирает план, каждый цикл переносит итоги в карточки
клиентов, в 08:00 пишет сводку. Запуск: python3 scripts/autopilot.py
Лог — out/autopilot.log.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lidogen import apply as apply_mod  # noqa: E402
from lidogen.rebuild import rebuild  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "out"
STATE = DATA / "autopilot-state.json"
LOG = OUT / "autopilot.log"
CHECK_EVERY = 300  # секунд


def log(message: str) -> None:
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M} — {message}"
    print(line, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"done": {}}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def latest(pattern: str) -> Path | None:
    files = sorted(DATA.glob(pattern), reverse=True)
    return files[0] if files else None


def job_apply(day: str) -> None:
    """Итоги из карточек → в историю клиентов. Идемпотентно."""
    plan, fresh = latest("plan-*.json"), latest("fresh-*.json")
    if not plan:
        return
    paths = [plan] + ([fresh] if fresh else [])
    summary = apply_mod.apply_day(paths, DATA / "comments.json", DATA / "clients.json", day)
    if summary["applied"]:
        OUT.mkdir(exist_ok=True)
        (OUT / f"itogi-{day}.md").write_text(
            apply_mod.to_markdown(summary, paths, DATA / "comments.json"), encoding="utf-8")
        log(f"перенёс итоги: {len(summary['applied'])} — {', '.join(summary['applied'][:3])}")


def job_rebuild(day: str) -> None:
    result = rebuild(dt.date.fromisoformat(day))
    log(f"пересобрал день: {result['сегодня']} звонков, сделано {result['сделано']}, просрочек {result['просрочено']}")


def job_report(day: str) -> None:
    clients = DATA / "clients.json"
    total = len(json.loads(clients.read_text(encoding="utf-8"))["clients"]) if clients.exists() else 0
    comments = DATA / "comments.json"
    done = len(json.loads(comments.read_text(encoding="utf-8"))) if comments.exists() else 0
    text = (f"# Сводка на {day}\n\n"
            f"Клиентов с историей: {total}. Карточек с итогом: {done}.\n\n"
            f"Отчёт по звонкам — в `out/itogi-{day}.md`.\n")
    OUT.mkdir(exist_ok=True)
    (OUT / f"svodka-{day}.md").write_text(text, encoding="utf-8")
    log(f"сводка за {day} готова")


def cycle(force: bool = False) -> None:
    now = dt.datetime.now()
    day = now.date().isoformat()
    state = load_state()
    done = state.setdefault("done", {})

    # итоги переносим на каждом цикле — это дешёво и безопасно
    job_apply(day)

    if force or (now.hour >= 7 and done.get("rebuild") != day):
        job_rebuild(day)
        done["rebuild"] = day
    if force or (now.hour >= 8 and done.get("report") != day):
        job_report(day)
        done["report"] = day

    done["last_tick"] = now.isoformat(timespec="seconds")
    save_state(state)


if __name__ == "__main__":
    force = "--once" in sys.argv
    log("автопилот запущен: итоги — каждый цикл, план в 07:00, сводка в 08:00")
    cycle(force=True)
    if force:
        raise SystemExit(0)
    while True:
        time.sleep(CHECK_EVERY)
        cycle()
