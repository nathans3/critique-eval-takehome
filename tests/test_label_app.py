"""The labelling page writes the second labeller's answers into the sheets, so it must store
exactly what was clicked, refuse anything else, never leak the answer key to the page, and
serve nothing outside the screenshots."""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout

from critique_eval import label_app, sheets


def _fresh_dir() -> str:
    d = tempfile.mkdtemp()
    with redirect_stdout(io.StringIO()):
        sheets.make(d)
    return d


class SaveAnswer(unittest.TestCase):
    def setUp(self):
        self.dir = _fresh_dir()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_stores_the_canonical_answer_and_touches_nothing_else(self):
        before = sheets._read_rows(os.path.join(self.dir, sheets.LINKS))
        item = before[3]["item"]
        self.assertEqual(label_app.save_answer(self.dir, "links", item, "S", "hard one"), "strong")
        after = sheets._read_rows(os.path.join(self.dir, sheets.LINKS))
        self.assertEqual(after[3]["your_label"], "strong")
        self.assertEqual(after[3]["your_note"], "hard one")
        for i, (b, a) in enumerate(zip(before, after)):
            if i != 3:
                self.assertEqual(b, a)
        self.assertEqual(label_app.save_answer(self.dir, "rules", before[0]["item"].replace("L", "R"), "12"), "kr-12")
        self.assertEqual(label_app.save_answer(self.dir, "rules", "R02", "none"), "none")
        self.assertEqual(label_app.save_answer(self.dir, "links", item, ""), "")          # clearing works
        self.assertEqual([f for f in os.listdir(self.dir) if f.endswith(".tmp")], [])

    def test_refuses_bad_input(self):
        for sheet, item, value in (("links", "L01", "maybe"), ("rules", "R01", "kr-15"), ("rules", "R01", "strong"),
                                   ("links", "L99", "s"), ("nope", "L01", "s")):
            with self.assertRaises(ValueError, msg=(sheet, item, value)):
                label_app.save_answer(self.dir, sheet, item, value)

    def test_saved_answers_are_scored(self):
        label_app.save_answer(self.dir, "links", "L01", "n")
        self.assertIn("Planted-problem links (1 pairs answered", sheets.score(self.dir))


class PageData(unittest.TestCase):
    def test_no_answers_leak_to_the_page(self):
        d = _fresh_dir()
        try:
            payload = label_app.items(d, label_app.context())
        finally:
            shutil.rmtree(d)
        links, rules = payload["sheets"]["links"], payload["sheets"]["rules"]
        self.assertEqual((len(links), len(rules)), (50, 30))
        self.assertTrue(all(r["answer"] == "" for r in links + rules))
        self.assertEqual(set(links[0]), set(sheets.LINK_COLS) - {"your_label", "your_note"}
                         | {"answer", "note", "finding_box", "planted_box"})
        self.assertEqual(set(rules[0]), set(sheets.REJ_COLS) - {"your_rule", "your_note"} | {"answer", "note", "finding_box"})
        self.assertEqual([r["id"] for r in payload["rules"]], [f"kr-{i:02d}" for i in range(1, 15)])


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = _fresh_dir()
        cls.server = label_app.make_server(cls.dir, 0)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.dir)

    def _get(self, path):
        try:
            with urllib.request.urlopen(self.url + path) as r:
                return r.status, r.headers.get("Content-Type"), r.read()
        except urllib.error.HTTPError as e:
            return e.code, None, b""

    def _post(self, obj):
        req = urllib.request.Request(self.url + "/api/answer", data=json.dumps(obj).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_items_and_screenshots(self):
        self.assertEqual(self._get("/")[0], 200)
        status, ctype, body = self._get("/api/items")
        self.assertEqual((status, ctype), (200, "application/json"))
        self.assertEqual(len(json.loads(body)["sheets"]["links"]), 50)
        status, ctype, body = self._get("/screens/s05.png")
        self.assertEqual((status, ctype, body[:4]), (200, "image/png", b"\x89PNG"))

    def test_nothing_else_is_served(self):
        for path in ("/screens/../labels/planted.json", "/answer_key/gold_links.json", "/screens/s05.html",
                     "/labelling/links_sheet.csv"):
            self.assertEqual(self._get(path)[0], 404, path)

    def test_answers_round_trip(self):
        self.assertEqual(self._post({"sheet": "links", "item": "L02", "value": "p"}), (200, {"ok": True, "value": "partial"}))
        self.assertEqual(sheets._read_rows(os.path.join(self.dir, sheets.LINKS))[1]["your_label"], "partial")
        status, out = self._post({"sheet": "links", "item": "L02", "value": "maybe"})
        self.assertEqual((status, out["ok"]), (400, False))


if __name__ == "__main__":
    unittest.main()
