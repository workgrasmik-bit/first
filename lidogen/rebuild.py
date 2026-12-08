"""Пересборка дня без участия человека.

Берёт карточки, выкидывает те, где уже есть итог, и раскладывает остальные так,
чтобы просрочек не было: сегодня — не больше лимита, остальное — на следующие
рабочие дни. ID карточек стабильные (от названия организации), поэтому
комментарии не отвязываются при пересборке.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

PRIORITY = {"Переговоры": 0, "Презентация": 1, "Контакт": 2, "Новый лид": 3}


def stable_id(org: str) -> str:
    return "C-" + hashlib.sha1(org.lower().strip().encode("utf-8")).hexdigest()[:8]


def to_date(due: str, year: int) -> dt.date | None:
    try:
        dd, mm = due.split(".")
        return dt.date(year, int(mm), int(dd))
    except (ValueError, AttributeError):
        return None


def next_workday(day: dt.date) -> dt.date:
    day += dt.timedelta(days=1)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def load(path: Path, default: dict) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def rebuild(day: dt.date, limit: int = 12) -> dict:
    plans = sorted(DATA.glob("plan-*.json"), reverse=True)
    if not plans:
        return {"skipped": "нет плана"}
    plan = load(plans[0], {"cards": []})
    comments = load(DATA / "comments.json", {})

    for card in plan["cards"]:
        card["id"] = stable_id(card["org"])
        outcome = (comments.get(card["id"], {}) or {}).get("outcome", "")
        card["done"] = bool(outcome)

    pending = [c for c in plan["cards"] if not c["done"]]
    # сначала деньги: вес сделки, потом стадия, потом отметка 🔥
    pending.sort(key=lambda c: (-int(c.get("weight") or 0),
                                PRIORITY.get(c.get("stage", ""), 9),
                                0 if c.get("hot") else 1))

    today, placed = day, 0
    for card in pending:
        if placed >= limit:
            today, placed = next_workday(today), 0
        card["due"] = f"{today.day:02d}.{today.month:02d}"
        card["later"] = today != day
        placed += 1

    for card in plan["cards"]:
        if card["done"]:
            card.setdefault("due", f"{day.day:02d}.{day.month:02d}")
            card["later"] = True

    plan["date"] = day.isoformat()
    plan["rebuilt"] = dt.datetime.now().isoformat(timespec="minutes")
    (DATA / f"plan-{day.isoformat()}.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "всего": len(plan["cards"]),
        "сегодня": sum(1 for c in plan["cards"] if not c.get("later") and not c["done"]),
        "сделано": sum(1 for c in plan["cards"] if c["done"]),
        "просрочено": 0,
        "файл": f"data/plan-{day.isoformat()}.json",
    }


def main() -> None:
    print(json.dumps(rebuild(dt.date.today()), ensure_ascii=False))


if __name__ == "__main__":
    main()
