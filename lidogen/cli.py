"""CLI: python -m lidogen.cli <команда>."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from .plan import build_plan, stats, to_markdown
from .store import Store
from .xlsx import export


def _today(value: str | None) -> dt.date:
    return dt.date.fromisoformat(value) if value else dt.date.today()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lidogen", description="Лиды и план звонков")
    p.add_argument("--store", default="data/leads.json")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name, help_text in [("plan", "план звонков на день"),
                            ("day", "план + XLSX + отметка даты прогона"),
                            ("stats", "сводка по воронке")]:
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--date")
        sp.add_argument("--limit", type=int, default=20)
        if name != "stats":
            sp.add_argument("--out", default="out/lidy.xlsx")

    sp = sub.add_parser("add-lead", help="добавить лид из JSON (файл или stdin)")
    sp.add_argument("file", nargs="?", help="путь к JSON; без него читаем stdin")
    sp.add_argument("--force", action="store_true", help="записать, несмотря на замечания")

    sp = sub.add_parser("add-tender", help="добавить закупку из JSON")
    sp.add_argument("file", nargs="?")

    sp = sub.add_parser("log", help="итог звонка")
    sp.add_argument("id")
    sp.add_argument("--result", required=True,
                    help="дозвон | кп | сделка | отказ | нет ответа")
    sp.add_argument("--comment", default="")
    sp.add_argument("--next", dest="next_date", help="дата следующего шага, ГГГГ-ММ-ДД")

    sp = sub.add_parser("insert", help="план в формате листа «Сегодня» для вставки в Sheets")
    sp.add_argument("file", help="JSON со строками плана")
    sp.add_argument("--date", required=True, help="ГГГГ-ММ-ДД — для имён файлов")
    sp.add_argument("--out", default="out")
    sp.add_argument("--title", default="План звонков")
    sp.add_argument("--note", default="")

    sp = sub.add_parser("rebuild", help="пересобрать день без просрочек")
    sp.add_argument("--date")
    sp.add_argument("--limit", type=int, default=12)

    sp = sub.add_parser("apply", help="итоги дня из экрана звонков → в карточки клиентов")
    sp.add_argument("--plan", required=True)
    sp.add_argument("--fresh", help="второй файл: новые лиды")
    sp.add_argument("--comments", default="data/comments.json")
    sp.add_argument("--clients", default="data/clients.json")
    sp.add_argument("--date", required=True)

    args = p.parse_args(argv)
    store = Store(args.store)

    if args.cmd == "rebuild":
        from .rebuild import rebuild
        print(json.dumps(rebuild(_today(args.date), args.limit), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "apply":
        from . import apply as apply_mod
        plans = [args.plan] + ([args.fresh] if args.fresh else [])
        summary = apply_mod.apply_day(plans, args.comments, args.clients, args.date)
        out = Path("out") / f"itogi-{args.date}.md"
        out.parent.mkdir(exist_ok=True)
        out.write_text(apply_mod.to_markdown(summary, plans, args.comments), encoding="utf-8")
        print(f"перенесено: {len(summary['applied'])}, без итога: {len(summary['skipped'])}")
        print(f"сводка: {out}")
        return 0

    if args.cmd == "insert":
        from . import sheetio
        rows = json.loads(Path(args.file).read_text(encoding="utf-8"))
        tsv, md = sheetio.write(rows, args.out, args.date, args.title, args.note)
        print(f"строк: {len(rows)}\nTSV: {tsv}\nПлан: {md}")
        return 0

    if args.cmd in ("plan", "day", "stats"):
        today = _today(args.date)
        if args.cmd == "stats":
            print(json.dumps(stats(store, today), ensure_ascii=False, indent=2))
            return 0
        plan = build_plan(store, today, args.limit)
        md = to_markdown(store, plan, today)
        Path("out").mkdir(exist_ok=True)
        Path(f"out/plan-{today.isoformat()}.md").write_text(md, encoding="utf-8")
        print(md)
        if args.cmd == "day":
            path = export(store, args.out, plan, today)
            store.data.setdefault("meta", {})["last_run"] = today.isoformat()
            store.save()
            print(f"\nXLSX: {path}\nПлан: out/plan-{today.isoformat()}.md")
        return 0

    if args.cmd in ("add-lead", "add-tender"):
        raw = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        items = json.loads(raw)
        if isinstance(items, dict):
            items = [items]
        ok = 0
        for item in items:
            if args.cmd == "add-lead":
                added, why = store.add(item, force=getattr(args, "force", False))
            else:
                added, why = store.add_tender(item)
            print(("✓ " if added else "· ") + why)
            ok += added
        store.save()
        print(f"итого добавлено: {ok}")
        return 0

    if args.cmd == "log":
        found = store.log_call(args.id, args.result, args.comment, args.next_date)
        if not found:
            print(f"лид {args.id} не найден", file=sys.stderr)
            return 1
        store.save()
        print(f"✓ {args.id}: {args.result}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
