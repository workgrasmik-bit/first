"""Экран звонков: карточки на день + комментарий, который я уношу в карточку клиента.

Только стандартная библиотека, без зависимостей. Данные:
  data/plan-<дата>.json   — карточки дня (готовлю я)
  data/comments.json      — то, что написал менеджер (сохраняется сразу)
"""
from __future__ import annotations

import json
import os
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = Path(__file__).resolve().parent
COMMENTS = ROOT / "data" / "comments.json"
PORT = int(os.environ.get("PORT", "8080"))


def latest(pattern: str) -> dict:
    """Самый свежий файл по маске; если нет — пустой список."""
    files = sorted((ROOT / "data").glob(pattern), reverse=True)
    if not files:
        return {"date": date.today().isoformat(), "cards": []}
    return json.loads(files[0].read_text(encoding="utf-8"))


def today_plan() -> dict:
    return latest("plan-*.json")


def fresh_leads() -> dict:
    return latest("fresh-*.json")


def load_clients() -> dict:
    """Карточки клиентов, в которые уже перенесены итоги."""
    path = ROOT / "data" / "clients.json"
    if not path.exists():
        return {}
    clients = json.loads(path.read_text(encoding="utf-8")).get("clients", [])
    return {c["org"].lower().strip(): c for c in clients}


def table_rows() -> list[dict]:
    """Плоская таблица: план + новые + уже обработанные, с итогами."""
    comments = load_comments()
    clients = load_clients()
    rows = []
    for source_name, source in (("План", today_plan()), ("Новые", fresh_leads())):
        for card in source.get("cards", []):
            comment = comments.get(card["id"], {})
            client = clients.get(card["org"].lower().strip(), {})
            history = client.get("history", [])
            last = history[-1] if history else {}
            rows.append({
                "id": card["id"],
                "list": source_name,
                "org": card.get("org", ""),
                "region": card.get("region", ""),
                "stage": client.get("stage") or card.get("stage", ""),
                "phone": card.get("phones", [""])[0] if card.get("phones") else "",
                "contact": card.get("contact", ""),
                "task": card.get("task", ""),
                "due": card.get("due", ""),
                "next": client.get("next_date", ""),
                "outcome": comment.get("outcome", "") or last.get("label", ""),
                "comment": comment.get("comment", "") or last.get("comment", ""),
                "source": card.get("source") or card.get("note", ""),
            })
    return rows


def load_comments() -> dict:
    if COMMENTS.exists():
        return json.loads(COMMENTS.read_text(encoding="utf-8"))
    return {}


def save_comments(data: dict) -> None:
    COMMENTS.parent.mkdir(parents=True, exist_ok=True)
    tmp = COMMENTS.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(COMMENTS)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # тише в консoли
        pass

    def _json(self, payload: dict, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _csv(self, rows: list[dict]) -> None:
        import csv
        import io
        buffer = io.StringIO()
        fields = ["list", "org", "region", "stage", "phone", "contact",
                  "task", "due", "next", "outcome", "comment", "source"]
        writer = csv.DictWriter(buffer, fieldnames=fields, delimiter=";", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        body = ("\ufeff" + buffer.getvalue()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="lidogen.csv"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/api/log"):
            log_path = ROOT / "out" / "autopilot.log"
            lines = []
            if log_path.exists():
                lines = [l for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()][-15:]
            self._json({"lines": lines})
            return
        if self.path.startswith("/api/table"):
            self._json({"rows": table_rows()})
            return
        if self.path.startswith("/api/export"):
            self._csv(table_rows())
            return
        if self.path.startswith("/api/state"):
            plan = today_plan()
            comments = load_comments()
            cards = []
            for card in plan.get("cards", []):
                merged = dict(card)
                merged.update(comments.get(card["id"], {}))
                cards.append(merged)
            fresh_plan = fresh_leads()
            fresh = []
            for card in fresh_plan.get("cards", []):
                merged = dict(card)
                merged.update(comments.get(card["id"], {}))
                fresh.append(merged)
            self._json({"date": plan.get("date"), "cards": cards, "fresh": fresh})
            return

        page = APP / "index.html"
        body = page.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if not self.path.startswith("/api/comment"):
            self._json({"error": "not found"}, 404)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, 400)
            return

        card_id = payload.get("id")
        if not card_id:
            self._json({"error": "no id"}, 400)
            return

        comments = load_comments()
        current = comments.get(card_id, {})
        for key in ("comment", "outcome", "callback"):
            if key in payload:
                current[key] = payload[key]
        current["updated"] = date.today().isoformat()
        comments[card_id] = current
        save_comments(comments)
        self._json({"ok": True, "card": current})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Звонки на день: http://0.0.0.0:{PORT}")
    server.serve_forever()
