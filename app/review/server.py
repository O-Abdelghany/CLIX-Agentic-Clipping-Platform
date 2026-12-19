"""Stage 7 review page: a small local web page, standard library only (no new packages).

    python -m app.review.server data/episodes/<episode_id> [--from scorer|direct] [--port 8765]

Then open the printed address (http://127.0.0.1:8765) in a browser. For each clip: watch it,
then Approve, Reject, or move the start/end by some seconds and press Adjust (re-renders it).
"Export approved" copies the approved videos to stage7/<architecture>/final/.
The page listens on this computer only (127.0.0.1) and serves only rendered videos.
"""

import argparse
import html
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.review.review import decide, export_approved, review_items

SERVABLE = ("stage6", "stage7")  # only rendered videos can be read through the page


def safe_file(folder, rel: str) -> Path | None:
    """The .mp4 file `rel` inside the episode's stage6/ or stage7/ folder, or None."""
    root = Path(folder).resolve()
    path = (root / rel).resolve()
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return None
    if not parts or parts[0] not in SERVABLE or path.suffix != ".mp4" or not path.is_file():
        return None
    return path


def page_html(items: list[dict], architecture: str) -> str:
    rows = []
    for it in items:
        e = html.escape
        cid = e(it["clip_id"])
        if it["video"]:
            video = f'<video controls preload="metadata" src="/file?p={e(it["video"])}"></video>'
        else:
            video = f'<p class="err">not rendered: {e(it.get("error") or "")}</p>'
        rows.append(f"""
<section id="{cid}">
  <h2>{cid} <span class="state">{e(it["decision"] or "not decided")}</span></h2>
  <p class="title" dir="auto">{e(it["title"] or "(no title)")}</p>
  {video}
  <div class="controls">
    <button onclick="send('{cid}','approve')">Approve</button>
    <button onclick="send('{cid}','reject')">Reject</button>
    start <input type="number" step="0.5" id="s_{cid}" value="{it['start_shift']}"> s
    end <input type="number" step="0.5" id="e_{cid}" value="{it['end_shift']}"> s
    <button onclick="send('{cid}','adjust')">Adjust</button>
  </div>
  <input class="note" id="n_{cid}" placeholder="note (optional)" value="{e(it['note'] or '')}">
</section>""")
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>CLIX review ({html.escape(architecture)})</title>
<style>
 body {{ font-family: system-ui, Arial, sans-serif; max-width: 980px; margin: 2em auto; }}
 section {{ border-top: 1px solid #ccc; padding: 1em 0; }}
 video {{ height: 480px; background: #000; }}
 .title {{ font-size: 1.3em; }} .state {{ color: #666; font-weight: normal; }}
 .err {{ color: #b00; }} input[type=number] {{ width: 5em; }} .note {{ width: 60%; margin-top: .5em; }}
 #msg {{ position: fixed; top: 0; right: 0; background: #ffd; padding: .5em; }}
</style></head><body>
<h1>CLIX review: {html.escape(architecture)}</h1>
<p>Start/end: seconds to move the main part (negative = earlier). Adjust re-renders the clip.</p>
<button onclick="exportAll()">Export approved</button> <span id="msg"></span>
{''.join(rows) or '<p>No rendered clips yet. Run Stage 6 first.</p>'}
<script>
async function post(url, body) {{
  const r = await fetch(url, {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
                              body: JSON.stringify(body)}});
  return r.json();
}}
async function send(id, action) {{
  document.getElementById('msg').textContent = action === 'adjust' ? 'Rendering ' + id + '...' : '';
  const res = await post('/decide', {{clip_id: id, action: action,
    start_shift: parseFloat(document.getElementById('s_' + id).value) || 0,
    end_shift: parseFloat(document.getElementById('e_' + id).value) || 0,
    note: document.getElementById('n_' + id).value || null}});
  if (res.error) {{ document.getElementById('msg').textContent = id + ': ' + res.error; return; }}
  location.reload();
}}
async function exportAll() {{
  const res = await post('/export', {{}});
  document.getElementById('msg').textContent = res.error || (res.exported + ' clips -> ' + res.folder);
}}
</script></body></html>"""


def make_server(folder, architecture: str = "scorer", port: int = 8765) -> ThreadingHTTPServer:
    folder = Path(folder)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console quiet
            pass

        def _send(self, code, body: bytes, ctype: str, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                page = page_html(review_items(folder, architecture), architecture)
                return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            if url.path == "/file":
                path = safe_file(folder, parse_qs(url.query).get("p", [""])[0])
                if path is None:
                    return self._send(404, b"not found", "text/plain")
                data = path.read_bytes()
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):  # browsers ask for parts of a video to seek
                    a, _, b = rng[6:].partition("-")
                    start = int(a or 0)
                    end = min(int(b) if b else len(data) - 1, len(data) - 1)
                    return self._send(206, data[start:end + 1], "video/mp4",
                                      {"Content-Range": f"bytes {start}-{end}/{len(data)}",
                                       "Accept-Ranges": "bytes"})
                return self._send(200, data, "video/mp4", {"Accept-Ranges": "bytes"})
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                if self.path == "/decide":
                    return self._json(decide(folder, architecture, body.get("clip_id", ""),
                                             body.get("action", ""),
                                             float(body.get("start_shift") or 0),
                                             float(body.get("end_shift") or 0), body.get("note")))
                if self.path == "/export":
                    return self._json(export_approved(folder, architecture))
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            self._send(404, b"not found", "text/plain")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Stage 7: review the rendered clips in a browser")
    parser.add_argument("episode")
    parser.add_argument("--from", dest="architecture", choices=["scorer", "direct"], default="scorer")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    server = make_server(args.episode, args.architecture, args.port)
    print(f"Review page: http://127.0.0.1:{server.server_address[1]}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
