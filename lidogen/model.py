"""Модель лида: валидация, форматирование телефона, дедупликация."""
from __future__ import annotations

import datetime as dt
import re

STAGES = ["Новый", "Дозвон", "КП", "Сделка", "Отказ", "Не звонить"]
CLOSED = {"Отказ", "Не звонить"}
ROLES = ["заказчик", "подрядчик", "застройщик"]

PHONE_OK = re.compile(r"^8 \(\d{2,5}\) [\d\-]+$")


def format_phone(raw: str | None) -> str:
    """Приводит телефон к виду «8 (код) номер» — без «+».

    В Google Sheets номер, начинающийся с «+», превращается в формулу и ломает
    ячейку. Поэтому формат жёсткий, и он же проверяется в validate().
    """
    if not raw:
        return ""
    raw = str(raw).strip()
    parts = [p for p in re.split(r"\D+", raw) if p]
    if not parts:
        return ""
    if parts[0] in ("7", "8") and len(parts) > 1:
        parts = parts[1:]

    if len(parts) >= 2:
        code, digits = parts[0], "".join(parts[1:])
    else:
        digits = parts[0]
        if len(digits) in (10, 11) and digits[0] in "78":
            digits = digits[1:]
        code, digits = digits[:3], digits[3:]

    digits = re.sub(r"\D", "", digits)
    if len(digits) >= 4:
        head, a, b = digits[:-4], digits[-4:-2], digits[-2:]
        body = f"{head}-{a}-{b}" if head else f"{a}-{b}"
    else:
        body = digits
    return f"8 ({code}) {body}".strip()


def is_valid_phone(value: str) -> bool:
    return bool(value) and bool(PHONE_OK.match(value)) and not value.startswith("+")


def dedupe_key(lead: dict) -> str:
    """Ключ дедупликации: ИНН + номер закупки, иначе ИНН + объект."""
    inn = (lead.get("inn") or "").strip()
    tender = (lead.get("tender_no") or "").strip()
    if inn and tender:
        return f"{inn}|{tender}"
    if inn:
        obj = re.sub(r"\W+", "", (lead.get("object") or "").lower())[:40]
        return f"{inn}|{obj}"
    return "org|" + re.sub(r"\W+", "", (lead.get("org") or "").lower())[:60]


def validate(lead: dict) -> list[str]:
    """Возвращает список проблем. Пустой список — лид можно писать в таблицу."""
    problems = []
    if not lead.get("org"):
        problems.append("нет названия организации")
    if not lead.get("source_url"):
        problems.append("нет ссылки на источник")
    if not lead.get("inn"):
        problems.append("нет ИНН")
    phone = lead.get("phone") or ""
    if phone and not is_valid_phone(phone):
        problems.append(f"телефон не в формате «8 (код) номер»: {phone}")
    if lead.get("stage") not in STAGES:
        problems.append(f"неизвестная стадия: {lead.get('stage')}")
    for key in ("next_date", "last_call"):
        value = lead.get(key)
        if value:
            try:
                dt.date.fromisoformat(value)
            except ValueError:
                problems.append(f"{key} не ISO-дата: {value}")
    return problems


def score(lead: dict) -> float:
    """Приоритет для плана звонков: 🔥, роль, сумма."""
    s = 0.0
    if lead.get("hot"):
        s += 100
    role = lead.get("role")
    if role == "подрядчик":
        s += 30          # объект → подрядчик: главный канал
    elif role == "застройщик":
        s += 25
    s += min(float(lead.get("sum") or 0) / 1_000_000, 50)
    if lead.get("stage") == "КП":
        s += 20          # тёплые дороже холодных
    elif lead.get("stage") == "Дозвон":
        s += 10
    return s
