"""Генератор плана звонков на день."""
from __future__ import annotations

import datetime as dt

from .model import CLOSED, score

DEFAULT_LIMIT = 20
COOLDOWN_DAYS = 3


def _days_between(a: str, b: dt.date) -> int | None:
    if not a:
        return None
    try:
        return (b - dt.date.fromisoformat(a)).days
    except ValueError:
        return None


def build_plan(store, today: dt.date | None = None, limit: int = DEFAULT_LIMIT) -> list[dict]:
    """Кого звонить сегодня.

    Берём всех, у кого срок следующего шага наступил (или новый лид), выкидываем
    закрытых и тех, кому звонили меньше COOLDOWN_DAYS дней назад, и сортируем по
    приоритету: 🔥 → подрядчики по объектам → крупные суммы.
    """
    today = today or dt.date.today()
    queue = []
    for lead in store.leads:
        if lead.get("stage") in CLOSED:
            continue
        due = lead.get("next_date")
        if due and dt.date.fromisoformat(due) > today:
            continue
        cool = _days_between(lead.get("last_call", ""), today)
        if cool is not None and cool < COOLDOWN_DAYS and not lead.get("hot"):
            continue
        queue.append(lead)

    queue.sort(key=score, reverse=True)
    return queue[:limit]


def reason(lead: dict) -> str:
    """Короткая справка «почему звоним и с чем» — то, что менеджер читает перед набором."""
    bits = []
    role = lead.get("role")
    if role == "подрядчик":
        bits.append("подрядчик по объекту — площадку закупает он")
    elif role == "заказчик":
        bits.append("заказчик закупал напрямую")
    elif role == "застройщик":
        bits.append("застройщик — благоустройство двора")
    if lead.get("object"):
        bits.append(f"объект: {lead['object']}")
    if lead.get("sum"):
        bits.append(f"прошлая закупка {float(lead['sum']):,.0f} ₽".replace(",", " "))
    if lead.get("notes"):
        bits.append(lead["notes"])
    return "; ".join(bits)


def to_markdown(store, plan: list[dict], today: dt.date) -> str:
    lines = [f"# План звонков на {today:%d.%m.%Y} — {len(plan)} шт.", ""]
    for i, lead in enumerate(plan, 1):
        hot = " 🔥" if lead.get("hot") else ""
        lines.append(
            f"**{i}. {lead['org']}**{hot}  \n"
            f"{lead.get('contact_person') or '—'} · {lead.get('phone') or 'телефон не найден'} · "
            f"{lead.get('email') or ''}  \n"
            f"{reason(lead)}  \n"
            f"Следующий шаг: {lead.get('next_step') or 'первый контакт'} · [источник]({lead.get('source_url')})"
        )
        lines.append("")
    return "\n".join(lines)


def stats(store, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    by_stage: dict[str, int] = {}
    overdue = 0
    for lead in store.leads:
        by_stage[lead.get("stage", "Новый")] = by_stage.get(lead.get("stage", "Новый"), 0) + 1
        due = lead.get("next_date")
        if due and lead.get("stage") not in CLOSED and dt.date.fromisoformat(due) < today:
            overdue += 1
    return {
        "всего": len(store.leads),
        "по_стадиям": by_stage,
        "просрочено": overdue,
        "закупок": len(store.tenders),
    }
