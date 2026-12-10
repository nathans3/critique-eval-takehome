"""A local page for the second-labeller sheets: one question at a time, the screenshot beside
it, and every answer saved straight into labelling/*.csv (no spreadsheet app, no export).

    python3 -m critique_eval.sheets label        # opens http://127.0.0.1:8765

It only reads the sheets, the planted-problem list (to outline the planted element), the
critic runs (to outline where a finding points) and the designer's "don't flag" list. It never
reads the answer key, the matcher or the rules, so nothing on the page gives answers away.
Serves on 127.0.0.1 only.
"""
from __future__ import annotations

import csv
import json
import os
import re
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional

from .load import DataQuality, load_labels, load_prompt_runs
from .sheets import LINK_COLS, LINKS, OUT, REJ_COLS, REJECTIONS, ROOT, _norm_label, _norm_rule, _read_rows

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "label_page.html")
SCREENS = os.path.join(ROOT, "screens")
SHEETS = {"links": (LINKS, LINK_COLS, "your_label"), "rules": (REJECTIONS, REJ_COLS, "your_rule")}
_LOCK = threading.Lock()


def context() -> dict:
    """What the page shows besides the sheets: screen names and sizes, box positions, the rules."""
    dq = DataQuality()
    labels = load_labels(os.path.join(ROOT, "labels"), dq)
    runs = [load_prompt_runs(os.path.join(ROOT, "runs", p), labels, dq) for p in "ab"]
    return {
        "screens": {sid: {"name": f"{s.product}: {s.name}", "size": list(s.image_size)}
                    for sid, s in labels.screens.items()},
        "planted_boxes": {i.issue_id: list(i.bbox) if i.bbox else None
                          for s in labels.screens.values() for i in s.issues},
        "finding_boxes": {f.finding_id: list(f.bbox) if f.bbox else None
                          for pr in runs for r in pr.run_ids() for f in pr.findings(r)},
        "rules": [{"id": k["rejection_id"], "applies_to": k.get("applies_to", ""),
                   "words": k.get("designer_words", ""),
                   "screens": k.get("screens", "any")} for k in labels.rejections],
    }


def items(sheet_dir: str, ctx: dict) -> dict:
    """Both sheets' rows, with the current answers, plus the boxes for each row."""
    out = {}
    for key, (name, _cols, answer_col) in SHEETS.items():
        rows = _read_rows(os.path.join(sheet_dir, name))
        for r in rows:
            r["answer"] = r.pop(answer_col, "").strip()
            r["note"] = r.pop("your_note", "")
            r["finding_box"] = ctx["finding_boxes"].get(r.get("finding_id"))
            if key == "links":
                r["planted_box"] = ctx["planted_boxes"].get(r.get("planted_id"))
        out[key] = rows
    return {"sheets": out, "screens": ctx["screens"], "rules": ctx["rules"]}


def save_answer(sheet_dir: str, sheet: str, item: str, value: str, note: Optional[str] = None) -> str:
    """Write one answer (and optionally its note) into the sheet; return the stored value.
    An empty value clears the answer. Raises ValueError for an unknown sheet, item or answer."""
    if sheet not in SHEETS:
        raise ValueError(f"unknown sheet {sheet!r}")
    name, cols, answer_col = SHEETS[sheet]
    value = (value or "").strip()
    if value:
        stored = _norm_label(value) if sheet == "links" else _norm_rule(value)
        if stored is None or (sheet == "rules" and stored != "none" and not re.fullmatch(r"kr-(0[1-9]|1[0-4])", stored)):
            raise ValueError(f"not a valid answer: {value!r}")
    else:
        stored = ""
    path = os.path.join(sheet_dir, name)
    with _LOCK:
        rows = _read_rows(path)
        match = [r for r in rows if r.get("item") == item]
        if not match:
            raise ValueError(f"no item {item!r} in {name}")
        match[0][answer_col] = stored
        if note is not None:
            match[0]["your_note"] = note.strip()
        fd, tmp = tempfile.mkstemp(dir=sheet_dir, suffix=".tmp")
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, path)                        # never leaves a half-written sheet
    return stored


def make_server(sheet_dir: str, port: int) -> ThreadingHTTPServer:
    ctx = context()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json")

        def do_GET(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                with open(PAGE, "rb") as fh:
                    self._send(200, fh.read(), "text/html; charset=utf-8")
            elif path == "/api/items":
                self._json(200, items(sheet_dir, ctx))
            elif re.fullmatch(r"/screens/s\d{2}\.png", path):
                f = os.path.join(SCREENS, os.path.basename(path))
                if os.path.exists(f):
                    with open(f, "rb") as fh:
                        self._send(200, fh.read(), "image/png")
                else:
                    self._send(404, b"not found", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):  # noqa: N802
            if self.path != "/api/answer":
                return self._send(404, b"not found", "text/plain")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                stored = save_answer(sheet_dir, body.get("sheet", ""), body.get("item", ""),
                                     body.get("value", ""), body.get("note"))
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"ok": False, "error": str(e)})
            self._json(200, {"ok": True, "value": stored})

        def log_message(self, *args):                # keep the terminal quiet
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(sheet_dir: str = OUT, port: int = 8765, open_browser: bool = True) -> None:
    for p in [port] + list(range(port + 1, port + 20)):
        try:
            server = make_server(sheet_dir, p)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"no free port between {port} and {port + 19}")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Labelling page: {url}\nAnswers are saved to {os.path.relpath(sheet_dir)}/ as you click. "
          f"Press Ctrl+C here when you're done.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Your answers are saved.")
    finally:
        server.server_close()


__all__ = ["serve", "save_answer", "items", "context", "make_server"]
