"""Выгрузка плана в формате листа «Сегодня» — для вставки в Google Sheets.

Связка без API на запись: я читаю таблицу экспортом, считаю план локально и
отдаю TSV. Вставка TSV в выделенный диапазон раскладывает значения по колонкам.
"""
from __future__ import annotations

import re
from pathlib import Path

# столбцы листа «Сегодня»: A срок, B кому звонить, C что сделать, D контакт,
# E итог, F комментарий, G перезвонить
COLUMNS = ["Срок", "Кому звонить", "Что сделать · справка", "Контакт",
           "Итог", "Комментарий", "Перезвонить"]

def strip_plus(text: str) -> str:
    """Убирает «+» из телефонов: в Google Sheets номер с «+» становится формулой.

    Код города здесь не угадываем — длина кода в РФ от 3 до 5 цифр, ошибка в
    разборе даёт неверный номер. Номер приводится к «8 …», форматирование
    делается там, где код известен.
    """
    if not text:
        return ""
    return str(text).replace("+7", "8 ").replace("+", "")


def _cell(value: str) -> str:
    """Готовит значение к вставке.

    Google Sheets при вставке TSV режет ячейку по переводу строки, поэтому все
    переносы внутри значения схлопываются: таблица должна получить ровно по
    7 колонок на строку, иначе поедет вся раскладка.
    """
    text = str(value or "").replace("\t", " ").replace("\r", "")
    text = text.replace("\n———\n", " • ").replace("———\n", " ").replace("\n", " • ")
    return " ".join(text.split())


def to_tsv(rows: list[dict]) -> str:
    out = []
    for row in rows:
        cells = [
            _cell(row.get("due", "")),
            _cell(strip_plus(row.get("who", ""))),
            _cell(strip_plus(row.get("task", ""))),
            _cell(strip_plus(row.get("contact", ""))),
            _cell(row.get("result", "")),
            _cell(row.get("comment", "")),
            _cell(row.get("callback", "")),
        ]
        out.append("\t".join(cells))
    return "\n".join(out) + "\n"


def to_markdown(rows: list[dict], title: str, note: str = "") -> str:
    lines = [f"# {title}", ""]
    if note:
        lines += [note, ""]
    for i, row in enumerate(rows, 1):
        who = row.get("who", "").replace("\n", " — ")
        task = row.get("task", "").replace("\n", " ")
        lines.append(f"**{i}. {who}**  \n{task}  \nКонтакт: {row.get('contact', '—')}  \n")
    return "\n".join(lines)


def write(rows: list[dict], out_dir: str | Path, date: str, title: str, note: str = "") -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tsv = out / f"segodnya-{date}.tsv"
    md = out / f"plan-{date}.md"
    tsv.write_text(to_tsv(rows), encoding="utf-8")
    md.write_text(to_markdown(rows, title, note), encoding="utf-8")
    return tsv, md
