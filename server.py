"""A same-origin, loopback-only research UI. Only known reports and assets are served."""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("VECLIB_MAXIMUM_THREADS", "1")
import json
import re
import sys
import threading
import webbrowser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import fitz

from engine import METRICS, Engine, change
from settings import CODES, GROUPS, HERE, PDF, manifest

HOST = "127.0.0.1:18731"
ORIGIN = "http://" + HOST
ASSETS = {
    "/": ("index.html", "text/html"),
    "/ui.js": ("ui.js", "application/javascript"),
    "/style.css": ("style.css", "text/css"),
}
PDF_LOCK = threading.Lock()


@lru_cache(maxsize=36)
def picture(code, n, mode, mark):
    if code not in CODES:
        raise ValueError
    with PDF_LOCK, fitz.open(PDF / (code + ".pdf")) as doc:
        if not 1 <= n <= len(doc):
            raise ValueError
        pg = doc[n - 1]
        rect = pg.rect
        hits = pg.search_for(mark) if mark else []
        if hits:
            y = hits[0].y0
            pg.draw_rect(
                fitz.Rect(48, y - 3, rect.width - 43, hits[0].y1 + 3),
                fill=(1, 0.81, 0.14),
                fill_opacity=0.36,
                color=None,
                overlay=True,
            )
        if mode == "clip":
            target = hits[0].y0 if hits else rect.height * 0.29
            h = rect.width * 0.49
            top = min(rect.height - h, max(0, target - h * 0.48))
            rect = fitz.Rect(25, top, rect.width - 25, top + h)
        zoom = (1000 if mode == "clip" else 300 if mode == "cover" else 1210) / rect.width
        return pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False).tobytes("png")


def metadata():
    records = []
    for row in manifest():
        code = row["code"]
        cells = {}
        for k, f in engine.facts[code].items():
            y, s = change(f)
            cells[k] = dict(**f, change=s, growth=y)
        records.append(dict(**row, **engine.stats[code], cells=cells))
    return dict(
        reports=records,
        metrics=METRICS,
        groups=GROUPS,
        dimensions=engine.vectors.shape[1],
        blocks=len(engine.chunks),
        facts=len(engine.ids),
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, status=200, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + ("" if kind.startswith("image") else "; charset=utf-8"))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "private, max-age=120" if kind == "image/png" else "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionError, BrokenPipeError):
            pass

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.send({}, 403)
        url = urlsplit(self.path)
        path = url.path
        if path in ASSETS:
            f, k = ASSETS[path]
            return self.send((HERE / "web" / f).read_bytes(), kind=k)
        if path == "/meta":
            return self.send(metadata())
        if path == "/reviews":
            p = HERE / "evaluation.json"
            return self.send(p.read_bytes() if p.exists() else [])
        m = re.fullmatch(r"/(page|clip|cover)/(\d{6})/(\d{1,3})\.png", path)
        if m:
            mode, code, n = m.groups()
            mark = parse_qs(url.query).get("mark", [""])[0][:42]
            try:
                return self.send(picture(code, int(n), mode, mark), kind="image/png")
            except (ValueError, RuntimeError):
                return self.send({}, 404)
        self.send({}, 404)

    def do_POST(self):
        if (
            self.headers.get("Host") != HOST
            or self.path != "/query"
            or self.headers.get("Origin") != ORIGIN
        ):
            return self.send({}, 403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n <= 0 or n > 2000:
                raise ValueError
            data = json.loads(self.rfile.read(n))
            return self.send(engine.answer(data["q"], data.get("company")))
        except (KeyError, TypeError, ValueError, AttributeError):
            return self.send({"error": "请检查问题长度和公司范围。"}, 400)
        except Exception:
            return self.send({"error": "无法完成本次检索，请检查本机索引。"}, 500)


if __name__ == "__main__":
    engine = Engine()
    httpd = ThreadingHTTPServer(("127.0.0.1", 18731), Handler)
    print("FinScope · " + ORIGIN, flush=True)
    if "--open" in sys.argv:
        webbrowser.open(ORIGIN)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.server_close()
