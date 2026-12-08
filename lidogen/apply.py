"""Итоги дня из экрана звонков → в карточку клиента и в историю.

Менеджер пишет только комментарий и жмёт итог. Здесь это превращается в:
  * запись в историю клиента;
  * новую стадию воронки;
  * дату следующего шага.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

STAGE_BY_OUTCOME = {
    "done": "Контакт",       # дозвонились — разговор состоялся
    "kp": "Презентация",     # КП ушло
    "meeting": "Переговоры", # встреча/конкретика
    "refusal": "Отказ",
    "noanswer": None,        # стадию не трогаем
    "postpone": None,
}

LABEL = {
    "done": "дозвонился",
    "kp": "КП отправлено",
    "meeting": "встреча",
    "noanswer": "недозвон",
    "refusal": "отказ",
    "postpone": "перенос",
}


def _iso(value: str, default: str) -> str:
    try:
        return dt.date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return default


def load(path: str | Path) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def apply_day(plan_path: str | Path | list, comments_path: str | Path,
              clients_path: str | Path, day: str) -> dict:
    """Сливает итоги дня в базу клиентов. Возвращает сводку.

    plan_path может быть списком: сначала карточки плана, потом новые лиды.
    """
    paths = plan_path if isinstance(plan_path, list) else [plan_path]
    cards_from: list[dict] = []
    for path in paths:
        cards_from.extend(load(path).get("cards", []))
    plan = {"cards": cards_from}
    comments = load(comments_path)
    clients = load(clients_path) or {"clients": []}
    by_key = {c["key"]: c for c in clients["clients"]}

    applied, skipped = [], []
    for card in plan["cards"]:
        comment = comments.get(card["id"], {})
        outcome = (comment.get("outcome") or "").strip()
        text = (comment.get("comment") or "").strip()
        if not outcome and not text:
            skipped.append(card["org"])
            continue

        key = card["org"].lower().strip()
        client = by_key.get(key)
        if client is None:
            client = {
                "key": key,
                "org": card["org"],
                "region": card.get("region", ""),
                "contact": card.get("contact", ""),
                "stage": card.get("stage", "Новый лид"),
                "history": [],
            }
            clients["clients"].append(client)
            by_key[key] = client

        if outcome in STAGE_BY_OUTCOME and STAGE_BY_OUTCOME[outcome]:
            client["stage"] = STAGE_BY_OUTCOME[outcome]

        callback = comment.get("callback") or ""
        client["next_date"] = _iso(
            callback,
            (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat(),
        )
        # отпечаток: повторный прогон не должен плодить записи в истории
        fingerprint = hashlib.sha1(
            f"{day}|{outcome}|{text}|{callback}".encode("utf-8")).hexdigest()[:12]
        if any(item.get("fp") == fingerprint for item in client["history"]):
            skipped.append(card["org"])
            continue

        client["history"].append({
            "date": day,
            "outcome": outcome,
            "label": LABEL.get(outcome, outcome),
            "comment": text,
            "callback": callback,
            "fp": fingerprint,
        })
        applied.append(client["org"])

    Path(clients_path).parent.mkdir(parents=True, exist_ok=True)
    Path(clients_path).write_text(
        json.dumps(clients, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"applied": applied, "skipped": skipped, "date": day}


def to_markdown(summary: dict, plan_path: str | Path | list, comments_path: str | Path) -> str:
    paths = plan_path if isinstance(plan_path, list) else [plan_path]
    cards_from: list[dict] = []
    for path in paths:
        cards_from.extend(load(path).get("cards", []))
    plan = {"cards": cards_from}
    comments = load(comments_path)
    lines = [f"# Итоги дня {summary['date']}", ""]
    lines.append(f"Перенесено в карточки клиентов: **{len(summary['applied'])}**; "
                 f"без итога осталось: {len(summary['skipped'])}.")
    lines.append("")
    if not summary["applied"]:
        lines.append("_Итогов пока нет — менеджер ещё не проставил._")
        return "\n".join(lines)

    for card in plan.get("cards", []):
        c = comments.get(card["id"], {})
        if not c.get("outcome") and not c.get("comment"):
            continue
        label = LABEL.get(c.get("outcome", ""), c.get("outcome") or "—")
        lines.append(f"**{card['org']}** — {label}")
        if c.get("comment"):
            lines.append(f"> {c['comment']}")
        if c.get("callback"):
            lines.append(f"Перезвонить: {c['callback']}")
        lines.append("")
    return "\n".join(lines)
