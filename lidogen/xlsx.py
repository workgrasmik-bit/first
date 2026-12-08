"""Экспорт в XLSX с шестью листами — та же структура, что в Google-таблице."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .model import STAGES
from .plan import reason

HEAD_FILL = PatternFill("solid", fgColor="1F3864")
HOT_FILL = PatternFill("solid", fgColor="FCE4D6")
HEAD_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")


def _sheet(wb, title, headers, widths, rows, freeze="A2", filt=True):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[1].height = 32
    for row in rows:
        ws.append(row)
    for idx, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    if freeze:
        ws.freeze_panes = freeze
    if filt and rows:
        ws.auto_filter.ref = ws.dimensions
    return ws


def _link(ws, row: int, col: int, url: str):
    cell = ws.cell(row=row, column=col)
    if url:
        cell.hyperlink = url
        cell.value = "ссылка"
        cell.font = Font(color="0563C1", underline="single")


def export(store, path: str | Path, plan: list[dict], today: dt.date) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    # 1. Воронка
    funnel = _sheet(
        wb, "Воронка",
        ["ID", "Организация", "ИНН", "Регион", "Город", "Роль", "Контактное лицо",
         "Телефон", "E-mail", "Объект", "Сумма, ₽", "Закупка №", "Источник",
         "Стадия", "Следующий шаг", "Срок", "Заметки", "🔥"],
        [8, 42, 12, 20, 16, 11, 24, 19, 26, 34, 14, 20, 10, 12, 32, 11, 30, 5],
        [
            [l.get("id"), l.get("org"), l.get("inn"), l.get("region"), l.get("city"),
             l.get("role"), l.get("contact_person"), l.get("phone"), l.get("email"),
             l.get("object"), l.get("sum"), l.get("tender_no"), None,
             l.get("stage"), l.get("next_step"), l.get("next_date"), l.get("notes"),
             "🔥" if l.get("hot") else ""]
            for l in store.leads
        ],
    )
    for n, lead in enumerate(store.leads, start=2):
        _link(funnel, n, 13, lead.get("source_url", ""))
        funnel.cell(row=n, column=11).number_format = "# ##0 ₽"
        funnel.cell(row=n, column=16).number_format = "DD.MM.YYYY"
        if lead.get("hot"):
            funnel.cell(row=n, column=18).fill = HOT_FILL
    dv = DataValidation(type="list", formula1='"' + ",".join(STAGES) + '"', allow_blank=True)
    funnel.add_data_validation(dv)
    if store.leads:
        dv.add(f"L2:L{len(store.leads) + 1}")

    # 2. Сегодня — менеджер заполняет только три последние колонки
    today_rows = [
        [i, l.get("org"), l.get("contact_person") or "—", l.get("phone") or "не найден",
         l.get("email") or "", reason(l), "🔥" if l.get("hot") else "",
         "", "", ""]
        for i, l in enumerate(plan, 1)
    ]
    ws = _sheet(
        wb, "Сегодня",
        ["№", "Организация", "Контакт", "Телефон", "E-mail", "С чем звоним", "🔥",
         "Итог", "Комментарий", "Перезвонить"],
        [5, 40, 22, 18, 24, 60, 5, 16, 34, 13], today_rows,
    )
    ws.cell(row=1, column=1).comment = None
    for n in range(2, len(plan) + 2):
        ws.cell(row=n, column=10).number_format = "DD.MM.YYYY"

    # 3. Закупки
    tenders = _sheet(
        wb, "Закупки",
        ["Закупка №", "Объект", "Заказчик", "ИНН заказчика", "Регион", "Сумма, ₽",
         "Опубликовано", "Срок подачи", "Статус", "Источник"],
        [20, 48, 38, 13, 20, 14, 12, 12, 16, 10],
        [
            [t.get("no"), t.get("title"), t.get("customer"), t.get("customer_inn"),
             t.get("region"), t.get("sum"), t.get("published"), t.get("deadline"),
             t.get("status", "новая"), None]
            for t in store.tenders
        ],
    )
    for n, tender in enumerate(store.tenders, start=2):
        _link(tenders, n, 10, tender.get("url", ""))
        tenders.cell(row=n, column=6).number_format = "# ##0 ₽"

    # 4. История
    history = []
    for lead in store.leads:
        for item in lead.get("history", []):
            history.append([item.get("date"), lead.get("id"), lead.get("org"),
                            item.get("result"), item.get("comment")])
    _sheet(wb, "История", ["Дата", "ID лида", "Организация", "Итог", "Комментарий"],
           [12, 10, 40, 16, 50], history)

    # 5. Конкуренты
    competitors = []
    for item in store.data.get("competitors", []):
        if isinstance(item, dict):
            competitors.append([item.get("name"), item.get("what"),
                                item.get("where"), item.get("notes")])
        else:
            competitors.append(list(item))
    _sheet(wb, "Конкуренты", ["Конкурент", "Что поставляют", "Где пересекаемся", "Заметки"],
           [30, 40, 40, 40], competitors)

    # 6. Выезды
    _sheet(wb, "Выезды", ["Дата", "Город", "Цель", "Кого посетить", "Итог"],
           [12, 20, 40, 50, 40],
           [[v.get("date"), v.get("city"), v.get("goal"), v.get("targets"), v.get("result")]
            for v in store.data.get("visits", [])])

    wb.save(path)
    return path
