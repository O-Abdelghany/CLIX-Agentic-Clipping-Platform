"""Debug page: see every stage's input and output for one episode, and the compared options
side by side. Standard library only, read only (it never runs a stage or calls a model).

    python -m app.debug.server data/episodes/<episode_id> [--port 8766]

Then open http://127.0.0.1:8766 . Run or re-run any stage, then reload the page.
  Overview     which stage has output, counts, errors
  Timeline     the whole episode: YouTube "most replayed" (if saved), every scorer option,
               the clips of both architectures
  Stage 1      what the pipeline got (sentences, speakers, events, Stage 1 checks)
  Scorer       each scorer option's top windows side by side, with the transcript, + agreement
  Stage 3      architecture 1 and 2 side by side: input, every round (clip, checks, outcome),
               the clip's text, links to every model prompt and answer
  Stages 5-7   edit plans, rendered videos and review decisions, per architecture
  Files        every file of the episode (JSON shown pretty)
The page listens on this computer only (127.0.0.1) and serves files of this episode folder only.
"""

import argparse
import html
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from app.debug.collect import ARCHS, collect, read_json

e = html.escape
TEXT_TYPES = {".json": "text/plain", ".csv": "text/plain", ".txt": "text/plain", ".log": "text/plain",
              ".ass": "text/plain", ".jsonl": "text/plain", ".md": "text/plain"}


def t(sec) -> str:
    """Seconds as h:mm:ss (or m:ss)."""
    if sec is None:
        return "?"
    sec = float(sec)
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def link(rel: str, label: str | None = None) -> str:
    return f'<a href="/file?p={quote(rel)}" target="_blank">{e(label or rel)}</a>'


def lines_html(lines: list[dict], limit: int | None = None) -> str:
    if not lines:
        return '<p class="muted">(no text: sentence ids not found in Stage 1)</p>'
    shown = lines if limit is None else lines[:limit]
    rows = "".join(
        f'<div class="line{" cold" if s.get("cold") else ""}"><span class="meta">{e(s["id"])} '
        f'{t(s["start"])} {e(str(s["speaker"] or ""))}{" COLD OPEN" if s.get("cold") else ""}</span>'
        f'<span dir="auto">{e(s["text"])}</span></div>' for s in shown)
    more = f'<p class="muted">... {len(lines) - len(shown)} more lines</p>' if len(shown) < len(lines) else ""
    return f'<div class="lines">{rows}{more}</div>'


# ---------------- sections ----------------

def overview(d: dict) -> str:
    s1 = d["stage1"]
    rows = [("Stage 1", "stage1/episode.json" if s1["present"] else None,
             f'{s1["sentences"]} sentences, {t(s1["duration"])}' if s1["present"] else "missing")]
    for o in d["options"]:
        rows.append((f'Scorer option: {o["name"]}', o["file"], f'{len(o["windows"])} windows'))
    for a, info in d["archs"].items():
        counts = ", ".join(f"{k} {v}" for k, v in info["counts"].items()) or "no report"
        status = f'{len(info["accepted"])} clips accepted ({counts})' if info["present"] else "not run"
        if info["stopped"]:
            status += f' <b class="err">stopped: {e(info["stopped"])}</b>'
        rows.append((f"Stage 3 {a}", (ARCHS[a]["dir"] / "clips.json").as_posix(), status))
        later = d["later"][a]
        if later["edit"] is not None:
            rows.append((f"Stage 5 {a}", f"stage5/{a}/index.json",
                         f'{len(later["plans"])} edit plans'
                         + (f' <b class="err">{e(later["edit"].get("stopped"))}</b>'
                            if later["edit"].get("stopped") else "")))
        if later["render"] is not None:
            ok = sum(1 for r in later["renders"].values() if r.get("status") == "ok")
            rows.append((f"Stage 6 {a}", f"stage6/{a}/index.json",
                         f'{ok} rendered, {len(later["renders"]) - ok} failed'))
        if later["decisions"] is not None:
            rows.append((f"Stage 7 {a}", f"stage7/{a}/decisions.json",
                         f'{len(later["decisions"])} decisions'))
    if d["closed"]:
        rows.append(("Closed stages (kept, never re-run)", "closed.json",
                     e(", ".join(f"{k} ({v.get('closed_at', '')})" for k, v in d["closed"].items()))))
    body = "".join(f"<tr><td>{e(n)}</td><td>{link(f) if f and not Path(f).is_absolute() else e(f or '')}"
                   f"</td><td>{s}</td></tr>" for n, f, s in rows)
    return f"<table><tr><th>Step</th><th>Output file</th><th>Result</th></tr>{body}</table>"


def timeline(d: dict) -> str:
    dur = float(d["stage1"]["duration"] or 0) or 1.0
    width, label, row_h = 1100, 170, 24
    rows = []  # (row name, [mark]); mark = dict(a, b, fill, title, href, opacity, stroke)

    def x(sec):
        return label + (width - label) * max(0.0, min(float(sec), dur)) / dur

    def mark(a, b, fill, title, href=None, opacity=1.0, stroke=None):
        return {"a": a, "b": b, "fill": fill, "title": title, "href": href, "opacity": opacity,
                "stroke": stroke}

    if d["replay"]:
        bins = d["replay"]["bins"]
        top = max(b["value"] for b in bins) or 1
        rows.append(("YouTube most replayed", [mark(b["start"], b["end"], "#e8710a",
                     f'{t(b["start"])} replay {b["value"]:.2f}', opacity=b["value"] / top) for b in bins]))
    for o in d["options"]:
        ws = o["windows"]
        if not ws:
            continue
        lo, hi = min(w["score"] for w in ws), max(w["score"] for w in ws)
        span = (hi - lo) or 1
        marks = [mark(w["start"], w["end"], "#1a5fd0", f'{t(w["start"])}-{t(w["end"])} score {w["score"]:.3f}',
                      opacity=0.08 + 0.92 * (w["score"] - lo) / span) for w in sorted(ws, key=lambda w: w["score"])]
        marks += [mark(w["start"], w["end"], "none", f'top {w["rank"]}: {t(w["start"])}-{t(w["end"])}',
                       stroke="#000") for w in o["top"]]
        rows.append((f'scorer: {o["name"]}', marks))
    colors = {"scorer": "#188038", "direct": "#a142f4"}
    for a, info in d["archs"].items():
        if info["present"]:
            rows.append((f"clips: {a}", [mark(c["start"], c["end"], colors[a],
                         f'{c["clip_id"]} {t(c["start"])}-{t(c["end"])}', href=f'#{a}-{c["clip_id"]}')
                         for c in info["accepted"]]))
    if not rows:
        return '<p class="muted">Nothing to draw yet.</p>'
    parts = []
    for i, (name, marks) in enumerate(rows):
        y = i * row_h
        parts.append(f'<text x="4" y="{y + 16}" class="lbl">{e(name)}</text>'
                     f'<line x1="{label}" x2="{width}" y1="{y + row_h - 1}" y2="{y + row_h - 1}" stroke="#ddd"/>')
        for m in marks:
            stroke = f' stroke="{m["stroke"]}"' if m["stroke"] else ""
            r = (f'<rect x="{x(m["a"]):.1f}" y="{y + 3}" width="{max(1.5, x(m["b"]) - x(m["a"])):.1f}" '
                 f'height="{row_h - 6}" fill="{m["fill"]}" fill-opacity="{m["opacity"]:.2f}"{stroke}>'
                 f'<title>{e(m["title"])}</title></rect>')
            parts.append(f'<a href="{e(m["href"])}">{r}</a>' if m["href"] else r)
    h = len(rows) * row_h
    step = max(60, int(dur / 10) // 60 * 60)
    ticks = "".join(f'<text x="{x(s):.1f}" y="{h + 14}" class="tick">{t(s)}</text>'
                    for s in range(0, int(dur) + 1, step))
    return (f'<svg viewBox="0 0 {width + 40} {h + 20}" class="timeline">{"".join(parts)}{ticks}</svg>'
            '<p class="muted">Darker blue = higher score; black outline = that option\'s top windows. '
            'Hover for times; click a clip to jump to it.</p>')


def stage1_section(d: dict) -> str:
    s1 = d["stage1"]
    if not s1["present"]:
        return '<p class="err">No stage1/ folder.</p>'
    ev = ", ".join(f"{k} {v}" for k, v in sorted(s1["events"].items())) or "none"
    checks = s1["checks"] or {}
    failed = "".join(f'<li>{e(c.get("check", ""))}: {e("; ".join(map(str, c.get("details", [])[:3])))}</li>'
                     for c in s1["failed_checks"])
    src = s1["source"] or {}
    tools = "".join(f"<li><b>{e(k)}</b>: {e(str(v))}</li>" for k, v in s1["tools"].items())
    return (f'<p>Episode <b>{e(s1["episode_id"])}</b>, {t(s1["duration"])}, {s1["sentences"]} sentences '
            f'({s1["untimed"]} without times), {s1["speakers"]} speakers ({s1["turns"]} turns), events: {e(ev)}.</p>'
            f'<p>Video for render: {e(str(src.get("video_for_render") or "unknown"))}</p>'
            f'<p>Stage 1 checks: {e(json.dumps(checks))}</p>'
            + (f'<ul class="err">{failed}</ul>' if failed else "")
            + f'<details><summary>Tools</summary><ul>{tools}</ul></details>'
            f'<p><a href="/transcript" target="_blank">Open the full transcript</a></p>')


def scorer_section(d: dict) -> str:
    if not d["options"]:
        return ('<p class="muted">No scorer scores yet. Make them with '
                '<code>python -m scorer_compare score --episode &lt;episode&gt; --option trained</code> '
                '(and other options to compare).</p>')
    agree = "".join(f'<li>{e(r["a"])} vs {e(r["b"])}: {r["shared"]} of top {r["of"]} windows overlap</li>'
                    for r in d["agreement"])
    cols = []
    for o in d["options"]:
        items = "".join(f'<div class="card"><b>#{w["rank"]}</b> {t(w["start"])}-{t(w["end"])} '
                        f'<span class="score">{w["score"]:.3f}</span>'
                        f'<p dir="auto" class="snip">{e(w["text"][:400])}</p></div>' for w in o["top"])
        cols.append(f'<div class="col"><h3>{e(o["name"])}</h3><p class="muted">{e(o["file"])}</p>{items}</div>')
    return (f'<ul>{agree}</ul>' if agree else "") + f'<div class="cols">{"".join(cols)}</div>'


def round_html(rd: dict) -> str:
    clip, check = rd.get("clip", {}), rd.get("check", {})
    cold = clip.get("cold_open")
    probs = (check.get("code_problems") or []) + (check.get("meaning_problems") or []) + (clip.get("problems") or [])
    return (f'<div class="round"><b>Round {rd.get("round")}</b> '
            f'<span class="{"ok" if check.get("passed") else "err"}">{"passed" if check.get("passed") else "failed"}</span> '
            f'{e(str(clip.get("start_id")))}-{e(str(clip.get("end_id")))} '
            f'{t(clip.get("start"))}-{t(clip.get("end"))} ({clip.get("duration", 0):.0f} s)'
            + (f' + cold open {e(cold.get("sentence_id", ""))}' if cold else "")
            + f'<br><span class="muted">builder reason:</span> <span dir="auto">{e(str(clip.get("reason") or ""))}</span>'
            + (f'<br><span class="muted">trims:</span> {e("; ".join(clip["trims"]))}' if clip.get("trims") else "")
            + (f'<br><span class="muted">notes:</span> {e("; ".join(clip["notes"]))}' if clip.get("notes") else "")
            + (f'<ul class="err">{"".join(f"<li dir=auto>{e(p)}</li>" for p in probs)}</ul>' if probs else "")
            + (f'<br><span class="muted">checker fix:</span> <span dir="auto">{e(check["fix"])}</span>' if check.get("fix") else "")
            + f'<br><span class="muted">models: builder {e(str(clip.get("model")))}, checker {e(str(check.get("model")))}</span>'
            + f'<details><summary>clip text ({len(rd["lines"])} lines)</summary>{lines_html(rd["lines"])}</details></div>')


def arch_column(a: str, info: dict, d: dict) -> str:
    if not info["present"]:
        cmd = ("python -m app.checker.run &lt;episode&gt;" if a == "scorer"
               else "python -m app.direct.run &lt;episode&gt;")
        return f'<div class="col"><h3>{e(info["label"])}</h3><p class="muted">Not run yet: <code>{cmd}</code></p></div>'
    calls = " ".join(f'<a href="/calls?p={quote(c["file"])}" target="_blank">{e(c["file"])}</a> '
                     f'({c["count"]} calls{", " + str(c["errors"]) + " errors" if c["errors"] else ""})'
                     for c in info["calls"])
    inp = info["input"] or {}
    if a == "scorer":
        ws = inp.get("windows", [])
        inp_txt = f'{len(ws)} scorer windows from {e(str(inp.get("scores_file")))}'
    else:
        inp_txt = f'{len(inp.get("chunks", []))} chunks'
    skipped = inp.get("skipped_stage1") or []
    items = []
    accepted_ids = {c["clip_id"] for c in info["accepted"]}
    for it in info["items"]:
        final = it["rounds"][-1]["clip"] if it["rounds"] else {}
        anchor = f' id="{a}-{e(final.get("clip_id", ""))}"' if final.get("clip_id") in accepted_ids \
            and it.get("outcome") == "accepted" else ""
        where = (f'window {t(it.get("window_start"))}-{t(it.get("window_end"))}'
                 + (f' score {it["window_score"]:.3f}' if it.get("window_score") is not None else "")
                 + (f' rank {it["rank"]}' if it.get("rank") is not None else ""))
        items.append(f'<details class="item {e(it.get("outcome", ""))}"{anchor} '
                     f'{"open" if it.get("outcome") == "accepted" else ""}>'
                     f'<summary><b>{e(it.get("outcome", "?"))}</b> {e(final.get("clip_id", ""))} {where}'
                     + (f' <span class="muted">{e(it["reason"])}</span>' if it.get("reason") else "")
                     + f'</summary>{"".join(round_html(r) for r in it["rounds"])}</details>')
    return (f'<div class="col"><h3>{e(info["label"])}</h3>'
            f'<p>Input: {link(info["input_file"])}: {inp_txt}'
            + (f', <span class="err">{len(skipped)} Stage 1 records skipped</span>' if skipped else "")
            + f'</p><p>Model calls: {calls or "none"}</p>'
            + (f'<p class="err">Stopped: {e(info["stopped"])}</p>' if info["stopped"] else "")
            + f'<p>Output: {len(info["accepted"])} accepted. Click a line to open it.</p>{"".join(items)}</div>')


def stage3_section(d: dict) -> str:
    pairs = "".join(
        "<tr>" + "".join(
            (f'<td><a href="#{a}-{e(c["clip_id"])}">{e(c["clip_id"])}</a> {t(c["start"])}-{t(c["end"])} '
             f'({c["duration"]:.0f} s)</td>' if c else '<td class="muted">no matching clip</td>')
            for a, c in (("scorer", p["scorer"]), ("direct", p["direct"]))) + "</tr>"
        for p in d["pairs"])
    table = (f'<table><tr><th>Architecture 1</th><th>Architecture 2</th></tr>{pairs}</table>'
             '<p class="muted">Same row = the two clips cover the same moment (more than half overlaps).</p>'
             if pairs else "")
    cols = "".join(arch_column(a, info, d) for a, info in d["archs"].items())
    return table + f'<div class="cols">{cols}</div>'


def later_section(d: dict) -> str:
    cols = []
    for a in ARCHS:
        later = d["later"][a]
        if later["edit"] is None:
            cols.append(f'<div class="col"><h3>{a}</h3><p class="muted">No edit plans yet: '
                        f'<code>python -m app.edit.run &lt;episode&gt; --from {a}</code></p></div>')
            continue
        cards = []
        for cid, plan in later["plans"].items():
            r = later["renders"].get(cid, {})
            dec = (later["decisions"] or {}).get(cid, {})
            if r.get("video"):
                media = f'<video controls preload="none" src="/file?p={quote(r["video"])}"></video>'
            elif r:
                media = f'<p class="err">render failed: {e(str(r.get("error")))}</p>'
            else:
                media = '<p class="muted">not rendered</p>'
            pieces = "".join(f'<li>{e(p["kind"])}: episode {t(p["episode_start"])}-{t(p["episode_end"])} '
                             f'-> out {p["out_start"]:.1f}-{p["out_end"]:.1f} s</li>' for p in plan.get("pieces", []))
            caps = plan.get("captions", [])
            cards.append(f'<div class="card"><b>{e(cid)}</b> {plan.get("duration", 0):.0f} s '
                         + (f'<span class="ok">review: {e(dec.get("decision", ""))}</span>' if dec else "")
                         + f'<p dir="auto" class="title">{e(plan.get("title") or "(no title)")}</p>'
                         f'<ul>{pieces}</ul><p class="muted">{len(caps)} caption cues; first: '
                         f'<span dir="auto">{e(" | ".join(c["text"] for c in caps[:3]))}</span></p>'
                         + (f'<p class="muted">notes: {e("; ".join(plan.get("notes", [])))}</p>' if plan.get("notes") else "")
                         + f'{media} {link(f"stage5/{a}/{cid}.json", "edit plan JSON")}</div>')
        cols.append(f'<div class="col"><h3>{a}</h3>{"".join(cards)}</div>')
    return f'<div class="cols">{"".join(cols)}</div>'


def files_section(d: dict) -> str:
    rows = "".join(f'<tr><td>{link(f["path"])}</td><td>{f["bytes"]:,}</td></tr>' for f in d["files"]
                   if not f["path"].startswith("stage1/raw/"))
    return f'<details><summary>{len(d["files"])} files</summary><table>{rows}</table></details>'


CSS = """
body{font-family:system-ui,Arial,sans-serif;margin:0 1.5em 3em;color:#202124}
nav{position:sticky;top:0;background:#fff;padding:.6em 0;border-bottom:1px solid #ddd;z-index:2}
nav a{margin-right:1em} h2{margin-top:1.6em;border-bottom:2px solid #eee}
table{border-collapse:collapse} td,th{border:1px solid #ddd;padding:.3em .6em;text-align:left;vertical-align:top}
.cols{display:flex;gap:1em;align-items:flex-start} .col{flex:1;min-width:0;overflow-wrap:anywhere}
.card,.round{border:1px solid #ddd;border-radius:6px;padding:.5em;margin:.4em 0;background:#fafafa}
.snip{margin:.3em 0;font-size:.95em} .score{color:#1a5fd0;font-weight:bold}
.muted{color:#777} .err{color:#c5221f} .ok{color:#188038}
details.item{border-left:4px solid #bbb;padding-left:.5em;margin:.4em 0}
details.accepted{border-color:#188038} details.dropped{border-color:#c5221f} details.duplicate{border-color:#f9ab00}
.lines{max-height:420px;overflow:auto;border:1px solid #eee;background:#fff}
.line{padding:.15em .4em;border-bottom:1px solid #f3f3f3} .line.cold{background:#fff4e0}
.meta{color:#777;font-size:.8em;margin-right:.6em;white-space:nowrap}
.timeline{width:100%;max-width:1400px} .lbl{font-size:12px} .tick{font-size:10px;fill:#777}
video{height:420px;background:#000;display:block;margin:.4em 0} .title{font-size:1.2em;margin:.3em 0}
pre{white-space:pre-wrap;word-break:break-word;background:#f6f8fa;padding:.6em;max-height:500px;overflow:auto}
"""


def page_html(d: dict) -> str:
    sections = [("overview", "Overview", overview(d)), ("timeline", "Timeline", timeline(d)),
                ("stage1", "Stage 1 (input of everything)", stage1_section(d)),
                ("scorer", "Scorer options side by side", scorer_section(d)),
                ("stage3", "Stage 3: architecture 1 vs 2", stage3_section(d)),
                ("later", "Stages 5-7: edit plan, video, review", later_section(d)),
                ("files", "All files", files_section(d))]
    nav = "".join(f'<a href="#{k}">{e(n.split(" (")[0].split(":")[0])}</a>' for k, n, _ in sections)
    body = "".join(f'<h2 id="{k}">{e(n)}</h2>{s}' for k, n, s in sections)
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>CLIX debug {e(d["episode_id"])}</title>'
            f'<style>{CSS}</style></head><body><nav><b>CLIX debug: {e(d["episode_id"])}</b> &nbsp; {nav}'
            f'<span class="muted">(reload after running a stage)</span></nav>{body}</body></html>')


def calls_html(rel: str, calls: list) -> str:
    items = []
    for i, c in enumerate(calls, 1):
        answer = c.get("error") or json.dumps(c.get("answer"), ensure_ascii=False, indent=2)
        items.append(f'<details {"open" if i == 1 else ""}><summary><b>{i}. {e(str(c.get("step")))}</b> '
                     f'{e(str(c.get("schema")))}{" <b class=err>ERROR</b>" if c.get("error") else ""}</summary>'
                     + (f'<h4>System</h4><pre dir="auto">{e(c["system"])}</pre>' if c.get("system") else "")
                     + f'<h4>Prompt (input)</h4><pre dir="auto">{e(str(c.get("prompt")))}</pre>'
                     f'<h4>Answer (output)</h4><pre dir="auto">{e(answer)}</pre></details>')
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{e(rel)}</title><style>{CSS}</style>'
            f'</head><body><h2>{e(rel)}: {len(calls)} model calls</h2>{"".join(items)}</body></html>')


def transcript_html(d: dict) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>Transcript {e(d["episode_id"])}</title>'
            f'<style>{CSS} .lines{{max-height:none}}</style></head><body><h2>Transcript {e(d["episode_id"])}: '
            f'{len(d["sentences"])} sentences</h2>{lines_html(d["sentences"])}</body></html>')


# ---------------- server ----------------

def safe_path(folder, rel: str) -> Path | None:
    """The file `rel` inside the episode folder, or None (outside, missing, or a folder)."""
    root = Path(folder).resolve()
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None


def make_server(folder, port: int = 8766, replay_dir=None) -> ThreadingHTTPServer:
    folder = Path(folder)
    extra = {} if replay_dir is None else {"replay_dir": Path(replay_dir)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body: bytes, ctype: str, headers=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _html(self, text: str):
            self._send(200, text.encode("utf-8"), "text/html; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            rel = parse_qs(url.query).get("p", [""])[0]
            try:
                if url.path == "/":
                    return self._html(page_html(collect(folder, **extra)))
                if url.path == "/transcript":
                    return self._html(transcript_html(collect(folder, **extra)))
                if url.path == "/calls":
                    path = safe_path(folder, rel)
                    if path is None:
                        return self._send(404, b"not found", "text/plain")
                    return self._html(calls_html(rel, read_json(path, []) or []))
                if url.path == "/file":
                    return self._file(safe_path(folder, rel))
            except Exception as exc:  # show the problem instead of a blank page
                return self._send(500, f"debug page error: {type(exc).__name__}: {exc}".encode("utf-8"),
                                  "text/plain; charset=utf-8")
            self._send(404, b"not found", "text/plain")

        def _file(self, path):
            if path is None:
                return self._send(404, b"not found", "text/plain")
            if path.suffix == ".json":
                data = read_json(path, None)
                body = (json.dumps(data, ensure_ascii=False, indent=2) if data is not None
                        else path.read_text(encoding="utf-8", errors="replace"))
                return self._send(200, body.encode("utf-8"), "text/plain; charset=utf-8")
            if path.suffix in TEXT_TYPES:
                return self._send(200, path.read_bytes(), "text/plain; charset=utf-8")
            ctype = {".mp4": "video/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav"}.get(path.suffix)
            if ctype is None:
                return self._send(415, b"this file type is not shown", "text/plain")
            size = path.stat().st_size
            rng = self.headers.get("Range", "")
            start, end = 0, size - 1
            if rng.startswith("bytes="):  # browsers ask for parts of a video to seek
                a, _, b = rng[6:].partition("-")
                start, end = int(a or 0), min(int(b) if b else size - 1, size - 1)
            with open(path, "rb") as f:
                f.seek(start)
                data = f.read(end - start + 1)
            if rng:
                return self._send(206, data, ctype, {"Content-Range": f"bytes {start}-{end}/{size}",
                                                     "Accept-Ranges": "bytes"})
            return self._send(200, data, ctype, {"Accept-Ranges": "bytes"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="CLIX debug page: every stage's input and output")
    parser.add_argument("episode")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args(argv)
    if not Path(args.episode).is_dir():
        print(f"no folder {args.episode}")
        return 1
    server = make_server(args.episode, args.port)
    print(f"Debug page: http://127.0.0.1:{server.server_address[1]}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
