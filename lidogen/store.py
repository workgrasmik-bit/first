"""Хранилище: один JSON рядом с таблицей, дедупликация по ИНН и номеру закупки."""
from __future__ import annotations

import json
from pathlib import Path

from .model import dedupe_key, format_phone, validate

DEFAULT_PATH = Path("data/leads.json")


class Store:
    def __init__(self, path: str | Path = DEFAULT_PATH):
        self.path = Path(path)
        self.data = {"leads": [], "tenders": [], "visits": [], "meta": {}}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))

    # --- доступ ---
    @property
    def leads(self) -> list[dict]:
        return self.data["leads"]

    @property
    def tenders(self) -> list[dict]:
        return self.data["tenders"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # --- запись ---
    def add(self, lead: dict, force: bool = False) -> tuple[bool, str]:
        """Добавляет лид. Возвращает (добавлен, причина/пояснение)."""
        lead = dict(lead)
        lead["phone"] = format_phone(lead.get("phone"))
        lead.setdefault("stage", "Новый")
        lead.setdefault("hot", False)
        lead.setdefault("notes", "")
        lead.setdefault("history", [])
        lead["id"] = lead.get("id") or f"L-{len(self.leads) + 1:04d}"

        problems = validate(lead)
        if problems and not force:
            return False, "не прошёл проверку: " + "; ".join(problems)

        key = dedupe_key(lead)
        for existing in self.leads:
            if dedupe_key(existing) == key:
                if existing.get("stage") in ("Новый", "Дозвон") and lead.get("phone"):
                    existing["phone"] = existing.get("phone") or lead["phone"]
                    return False, f"дубль по ИНН, обновил телефон у {existing['id']}"
                return False, f"дубль по ИНН: {existing['id']} «{existing['org'][:40]}»"
        self.leads.append(lead)
        return True, f"добавлен {lead['id']}"

    def add_tender(self, tender: dict) -> tuple[bool, str]:
        no = (tender.get("no") or "").strip()
        if not no:
            return False, "нет номера закупки"
        if any(t.get("no") == no for t in self.tenders):
            return False, f"закупка {no} уже есть"
        tender["no"] = no
        self.tenders.append(tender)
        return True, f"добавлена закупка {no}"

    def log_call(self, lead_id: str, result: str, comment: str = "", next_date: str | None = None) -> bool:
        """Итог звонка → в историю лида + смена стадии и следующего шага."""
        for lead in self.leads:
            if lead["id"] == lead_id:
                lead["history"].append(
                    {"date": next_date or "", "result": result, "comment": comment}
                )
                lead["last_call"] = lead["history"][-1].get("date") or lead.get("last_call")
                if next_date:
                    lead["next_date"] = next_date
                lead["stage"] = {
                    "дозвон": "Дозвон",
                    "кп": "КП",
                    "сделка": "Сделка",
                    "отказ": "Отказ",
                }.get(result.lower(), lead.get("stage", "Новый"))
                return True
        return False

    def find(self, lead_id: str) -> dict | None:
        return next((lead for lead in self.leads if lead["id"] == lead_id), None)
