"""CLIX teammate kit: collect podcast clips and find where each one comes from in its episode.

Run the steps in order (see README.md):
  python collect.py check            my_config.json   # is the PC ready?
  python collect.py episodes         my_config.json   # pick top + normal episodes, write queries file
     (now open output/<podcast>/queries.txt and fix the guest names)
  python collect.py get-episodes     my_config.json   # download episode audio (original track) + fingerprint
  python collect.py search-links     my_config.json   # REQUIRED: page of TikTok/Instagram search links
     (find >= 3 fan/clipper accounts, search clips in your signed-in browser, copy links into your manual file)
  python collect.py find-clips       my_config.json   # search YouTube + list accounts + your manual links
  python collect.py get-clips        my_config.json   # download clip audio + metadata
  python collect.py match            my_config.json   # find each clip in its episode, filter, dedupe
  python collect.py spotcheck        my_config.json   # 10 random matches to confirm by ear
  python collect.py package          my_config.json   # one file per podcast to send to ammar
  python collect.py upgrade          my_config.json   # after updating the kit: re-run only what changed
  python collect.py stage1           my_config.json   # run the team's Stage 1 on whole matched episodes

Every step can be re-run: finished work is skipped. Add --podcast <slug> to run one podcast only.
The matching code in kit/ (match.py, run_test.py, spotcheck.py) is an exact copy of the code
used for ammar's runs, so everyone gets the same quality. Do not edit those three files.
"""
import argparse
import datetime
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "kit"))

KIT_VERSION = "1.2"
# What to re-run on data made by an older kit. Key = version that needs it; value = steps.
# (Same information as CHANGELOG.md, which explains why.) `python collect.py upgrade` uses this.
RERUN = {
    "1.1": ["spotcheck", "package"],     # spotcheck audio fix + engagement numbers in the share file
}
STEP_ORDER = ["episodes", "get-episodes", "find-clips", "get-clips", "match", "spotcheck", "package"]
# files that prove a step was done (for data made before versions were recorded)
STEP_FILES = {"episodes": "episodes.json", "find-clips": "candidates.json", "get-clips": "clips_meta.json",
              "match": "results.json", "spotcheck": "spotcheck.json"}
SCHEMA = "clix-clips/1"
AUDIO_EXT = (".m4a", ".mp4", ".webm", ".opus", ".mp3", ".ogg", ".aac", ".wav")
EPISODE_AUDIO = "wa[format_note*=original]/wa[format_note*=Default]/wa"
CLIP_AUDIO = "wa[format_note*=original]/wa[format_note*=Default]/wa[language=ar]/wa/worst"
CLIP_MIN_S, CLIP_MAX_S = 20, 600          # candidate clips outside this length are skipped
MIN_FAN_ACCOUNTS = 3                      # fan/clipper pages are a core source, not optional


# ----------------------------------------------------------------------------- helpers

def log(*a):
    print(*a, flush=True)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_config(path):
    cfg = load_json(path)
    if cfg is None:
        sys.exit(f"Config file not found: {path}")
    base = os.path.dirname(os.path.abspath(path))
    cfg["_base"] = base
    if not re.fullmatch(r"[a-z0-9_]+", cfg.get("person", "")):
        sys.exit('config: "person" must be your name in small English letters, e.g. "omar"')
    for p in cfg.get("podcasts", []):
        if not re.fullmatch(r"[a-z0-9_]+", p.get("slug", "")):
            sys.exit(f'config: podcast slug "{p.get("slug")}" must be small English letters/digits/_')
        if not p.get("channel_url"):
            sys.exit(f'config: podcast "{p["slug"]}" needs "channel_url" (the YouTube channel)')
    return cfg


def podcasts(cfg, only=None):
    ps = [p for p in cfg["podcasts"] if not only or p["slug"] == only]
    if only and not ps:
        sys.exit(f"No podcast with slug {only} in the config")
    return ps


def out_dir(cfg, p):
    return os.path.join(cfg["_base"], "output", p["slug"])


def cache_dir(cfg, p, kind):
    d = os.path.join(cfg["_base"], "cache", p["slug"], kind)
    os.makedirs(d, exist_ok=True)
    return d


def polite(cfg):
    return {"workers": 2, "sleep_s": 3, **cfg.get("polite", {})}


def ytdlp_base(cfg, platform=None):
    """Common yt-dlp arguments. Cookies are only sent to the platforms listed in the config."""
    args = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--sleep-requests", "1"]
    ck = cfg.get("cookies", {})
    if platform and platform in ck.get("use_for", ["instagram"]):
        if ck.get("file"):
            args += ["--cookies", os.path.join(cfg["_base"], ck["file"])]
        elif ck.get("from_browser"):
            args += ["--cookies-from-browser", ck["from_browser"]]
    return args


def ytdlp_json(cfg, url, platform=None, extra=()):
    r = subprocess.run(ytdlp_base(cfg, platform) + ["--flat-playlist", "-J", *extra, url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        log("  ! yt-dlp failed for", url, "->", (r.stderr.strip().splitlines() or ["?"])[-1][:200])
        return None
    return json.loads(r.stdout)


def platform_of(url):
    u = url.lower()
    for name in ("tiktok", "instagram", "facebook"):
        if name in u:
            return name
    return "youtube"


def video_key(url):
    """Stable id from a URL (YouTube id, TikTok/Instagram post id)."""
    m = re.search(r"(?:v=|youtu\.be/|shorts/|/video/|/reel/|/reels/|/p/)([\w-]+)", url)
    return m.group(1) if m else re.split(r"[/=?]", url.rstrip("/"))[-1]


def canonical(url):
    pl, key = platform_of(url), video_key(url)
    if pl == "youtube":
        return f"https://www.youtube.com/watch?v={key}"
    if pl == "instagram":
        return f"https://www.instagram.com/reel/{key}/"
    return url.split("?")[0].rstrip("/")


# ----------------------------------------------------------------------------- versions

def vtuple(v):
    return tuple(int(x) for x in str(v).split("."))


def read_state(cfg, p):
    """Which kit version made each step's output. Data from before 1.1 has no state file: 1.0."""
    od = out_dir(cfg, p)
    st = load_json(os.path.join(od, "state.json"))
    if st is None:
        st = {"steps": {}}
        for step, f in STEP_FILES.items():
            if os.path.exists(os.path.join(od, f)):
                st["steps"][step] = "1.0"
        if glob.glob(os.path.join(cfg["_base"], "cache", p["slug"], "episodes", "*.npy")):
            st["steps"]["get-episodes"] = "1.0"
        if glob.glob(os.path.join(cfg["_base"], "output", "share", f"*__{p['slug']}.json")):
            st["steps"]["package"] = "1.0"
    return st


def mark_done(cfg, p, step):
    if step not in STEP_ORDER:
        return
    st = read_state(cfg, p)
    st["steps"][step] = KIT_VERSION
    st["kit_version"] = KIT_VERSION
    save_json(os.path.join(out_dir(cfg, p), "state.json"), st)


def outdated_steps(cfg, p):
    """Steps already done with an older kit that a newer version says to re-run."""
    done = read_state(cfg, p)["steps"]
    todo = []
    for step in STEP_ORDER:
        if step not in done:
            continue
        if any(step in steps and vtuple(done[step]) < vtuple(v) for v, steps in RERUN.items()):
            todo.append(step)
    # a re-run step makes every later done step stale too (e.g. new match -> new spotcheck/package)
    if todo:
        first = STEP_ORDER.index(todo[0])
        todo = [s for s in STEP_ORDER[first:] if s in done and s not in ("episodes",)]
    return todo


def cmd_upgrade(cfg, args):
    """Bring finished work up to this kit version by re-running only the steps that changed."""
    log(f"kit version {KIT_VERSION}")
    any_work = False
    for p in podcasts(cfg, args.podcast):
        todo = outdated_steps(cfg, p)
        if not todo:
            log(f"[{p['slug']}] up to date")
            continue
        any_work = True
        log(f"[{p['slug']}] re-running: {', '.join(todo)} (see CHANGELOG.md for why)")
        for step in todo:
            sub = argparse.Namespace(**vars(args))
            sub.podcast, sub.redo = p["slug"], step in ("match",)
            STEPS[step](cfg, sub)
            mark_done(cfg, p, step)
            if step == "spotcheck":
                log(f"[{p['slug']}] spotcheck re-run: your earlier yes/no answers were kept. "
                    "Look again only at rows with an empty answer.")
    if not any_work:
        log("Nothing to upgrade.")


# ----------------------------------------------------------------------------- check

def cmd_check(cfg, args):
    ok = True
    log(f"CLIX kit version {KIT_VERSION}")

    def say(good, text, fix=""):
        nonlocal ok
        ok &= good
        log(("  OK   " if good else "  FIX  ") + text + ("" if good else f"\n         -> {fix}"))

    say(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "install Python 3.10 or newer")
    for mod in ("numpy", "scipy", "yt_dlp"):
        try:
            m = __import__(mod)
            say(True, f"{mod} {getattr(m, '__version__', '') or getattr(getattr(m, 'version', None), '__version__', '')}")
        except ImportError:
            say(False, f"{mod} missing", "pip install -r requirements.txt")
    say(shutil.which("ffmpeg") is not None, "ffmpeg on PATH", "winget install Gyan.FFmpeg, then open a NEW terminal")
    say(shutil.which("deno") is not None, "deno on PATH (YouTube downloads need it)",
        "winget install DenoLand.Deno, then open a NEW terminal")
    ck = cfg.get("cookies", {})
    if ck.get("file"):
        f = os.path.join(cfg["_base"], ck["file"])
        if os.path.exists(f):
            say(True, f"cookies file {ck['file']}")
        else:
            log(f"  NOTE cookies file {ck['file']} not found. Fine if you have no Instagram links; "
                "otherwise see README step 5.")
    for p in cfg["podcasts"]:
        say("PUT_" not in json.dumps(p, ensure_ascii=False), f"{p['slug']}: no placeholders left",
            "replace every PUT_... / example value in my_config.json")
        say(bool(p.get("show_names")), f"{p['slug']}: show_names", "add the show name(s) used in titles")
        mf = p.get("manual_urls_file")
        if mf and not os.path.exists(os.path.join(cfg["_base"], mf)):
            say(False, f"{p['slug']}: manual links file {mf}", "create it (it can be empty)")
    log("\nAll good, start with: python collect.py episodes " + args.config if ok else
        "\nFix the lines marked FIX, then run check again.")


# ----------------------------------------------------------------------------- episodes

def guess_guest(title, p):
    """Titles look like 'topic | guest | show'. Drop the parts that name the show or host."""
    names = [n.lower() for n in p.get("show_names", []) + p.get("hosts", [])]
    parts = [s.strip() for s in re.split(r"[|｜\-–—]", title) if s.strip()]
    rest = [s for s in parts if not any(n in s.lower() or s.lower() in n for n in names)]
    return rest[-1] if rest else title


def cmd_episodes(cfg, args):
    for p in podcasts(cfg, args.podcast):
        od = out_dir(cfg, p)
        ep_path = os.path.join(od, "episodes.json")
        if os.path.exists(ep_path) and not args.redo:
            eps = load_json(ep_path)
            have = {e["id"] for e in eps}
            new = [i for i in p.get("episode_ids", []) if i not in have]
            for e in eps:                                   # an id listed in the config is always used
                if e["id"] in p.get("episode_ids", []) and not e.get("use"):
                    e["use"], new = True, new + [e["id"]]
            eps += [{"id": i, "kind": "manual", "use": True} for i in new if i not in have]
            save_json(ep_path, eps)
            q_path = os.path.join(od, "queries.txt")
            if new and os.path.exists(q_path):
                with open(q_path, "a", encoding="utf-8") as f:
                    f.write("\n# --- added later: write the guest name(s) for these ---\n"
                            + "".join(f"{i} | \n" for i in new))
            log(f"[{p['slug']}] episodes.json exists, kept it"
                + (f"; added {len(new)} episode(s) from episode_ids: {new} (fill their guests in queries.txt)"
                   if new else " (to add episodes, list their YouTube ids in episode_ids)"))
            continue
        else:
            log(f"[{p['slug']}] listing videos of {p['channel_url']} ...")
            url = p["channel_url"].rstrip("/")
            data = ytdlp_json(cfg, url if url.endswith("/videos") else url + "/videos")
            if not data:
                continue
            min_s = 60 * p.get("min_episode_minutes", 30)
            vids = [e for e in data.get("entries", []) if (e.get("duration") or 0) >= min_s
                    and e.get("availability") in (None, "public")]
            vids.sort(key=lambda e: -(e.get("view_count") or 0))
            fixed = set(p.get("episode_ids", []))
            n_top, n_norm = p.get("top_episodes", 20), p.get("normal_episodes", 5)
            top = vids[:n_top]
            # "normal" = views between the 30th and 70th percentile of the rest, picked at random
            rest = vids[n_top:]
            band = rest[int(len(rest) * 0.3):int(len(rest) * 0.7)] or rest
            rng = random.Random(p["slug"])
            normal = rng.sample(band, min(len(band), n_norm + 3))   # +3 spares in case some have no clips
            chosen = [(e, "top") for e in top] + [(e, "normal") for e in normal[:n_norm]] + \
                     [(e, "spare") for e in normal[n_norm:]]
            known = {e["id"] for e, _ in chosen}
            chosen += [({"id": i}, "manual") for i in fixed if i not in known]
            eps = [{"id": e["id"], "title": e.get("title"), "views": e.get("view_count"),
                    "duration": e.get("duration"), "kind": kind, "use": kind != "spare"}
                   for e, kind in chosen]
            save_json(ep_path, eps)
            log(f"[{p['slug']}] {len(vids)} episodes on the channel -> picked {n_top} top + "
                f"{n_norm} normal (+ spares with use=false) -> {ep_path}")
        q_path = os.path.join(od, "queries.txt")
        if os.path.exists(q_path) and not args.redo:
            log(f"[{p['slug']}] queries.txt exists, keeping it")
            continue
        lines = ["# One line per episode:  episode_id | guest name ; other spelling ; franco spelling",
                 "# The guest names below were GUESSED from the titles. Fix them! Leave a line out to skip",
                 "# searching that episode. The code adds the show/host names from your config.", ""]
        for e in load_json(ep_path):
            if e.get("use"):
                lines += [f"# {e.get('title')}  ({e.get('views')} views, {e['kind']})",
                          f"{e['id']} | {guess_guest(e.get('title') or '', p)}", ""]
        with open(q_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        log(f"[{p['slug']}] wrote {q_path}  <- open it and fix the guest names before find-clips")


def used_episodes(cfg, p):
    eps = load_json(os.path.join(out_dir(cfg, p), "episodes.json"))
    if eps is None:
        sys.exit(f"[{p['slug']}] run the 'episodes' step first")
    return [e for e in eps if e.get("use")]


# ----------------------------------------------------------------------------- get-episodes

def dubbed(info):
    note = " ".join(str(info.get(k) or "") for k in ("format_note", "format", "language"))
    return "dubbed" in note.lower()


def cmd_get_episodes(cfg, args):
    import match
    for p in podcasts(cfg, args.podcast):
        d = cache_dir(cfg, p, "episodes")
        eps = used_episodes(cfg, p)
        for i, e in enumerate(eps, 1):
            if glob.glob(os.path.join(d, e["id"] + ".npy")):
                continue
            have = [f for f in glob.glob(os.path.join(d, glob.escape(e["id"]) + ".*"))
                    if f.endswith(AUDIO_EXT)]
            if not have:
                log(f"[{p['slug']}] {i}/{len(eps)} downloading episode {e['id']} ...")
                r = subprocess.run(ytdlp_base(cfg) + ["-f", EPISODE_AUDIO, "--write-info-json",
                                   "-o", os.path.join(d, "%(id)s.%(ext)s"),
                                   f"https://www.youtube.com/watch?v={e['id']}"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                if r.returncode != 0:
                    log("  ! failed:", (r.stderr.strip().splitlines() or ["?"])[-1][:200])
                    continue
                info = load_json(os.path.join(d, e["id"] + ".info.json"), {})
                if dubbed(info):
                    log(f"  ! {e['id']} came with a DUBBED audio track ({info.get('format_note')}). "
                        "Deleted it. Update yt-dlp and retry; tell ammar if it repeats.")
                    for f in glob.glob(os.path.join(d, glob.escape(e["id"]) + ".*")):
                        os.remove(f)
                    continue
                time.sleep(polite(cfg)["sleep_s"])
        log(f"[{p['slug']}] fingerprinting episodes (about 7 s each) ...")
        match.index_episodes(d)


# ----------------------------------------------------------------------------- find-clips

def expand_queries(p, guests):
    shows, hosts = p.get("show_names", []), p.get("hosts", [])
    tpls = p.get("query_templates", ["{guest} {show}", "{guest} {host}"])
    out = []
    for g in guests:
        for t in tpls:
            fills = [{"show": s, "host": h} for s in (shows or [""]) for h in (hosts or [""])]
            for f in fills:
                q = " ".join(t.format(guest=g, **f).split())
                if q and q not in out:
                    out.append(q)
    return out[:p.get("max_queries_per_episode", 6)]


def read_queries(path):
    rows = []
    if not os.path.exists(path):
        return rows
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        ep, guests = line.split("|", 1)
        rows.append((ep.strip(), [g.strip() for g in guests.split(";") if g.strip()]))
    return rows


def add(found, url, **kw):
    url = canonical(url)
    rec = found.setdefault(url, {"url": url, "platform": platform_of(url), "found_by": []})
    for k, v in kw.items():
        if k == "found_by":
            rec["found_by"].append(v)
        elif v is not None and rec.get(k) is None:
            rec[k] = v
    return rec


def all_accounts(cfg, p):
    """Accounts from the config + shared_fan_accounts.txt (general fan pages that post many podcasts).
    Shared pages are read as "multi": only posts naming this show, its host or a guest are kept."""
    accs, seen = [], set()
    for a in p.get("accounts", []):
        accs.append(a)
        seen.add(a["url"].rstrip("/").lower())
    shared = os.path.join(cfg["_base"], "shared_fan_accounts.txt")
    if p.get("use_shared_fan_accounts", True) and os.path.exists(shared):
        for line in open(shared, encoding="utf-8"):
            url = line.split("|")[0].strip()
            if url.startswith("http") and url.rstrip("/").lower() not in seen:
                seen.add(url.rstrip("/").lower())
                accs.append({"url": url, "source": "multi", "max_videos": 300, "shared": True})
    return accs


def ok_length(e):
    dur = e.get("duration")
    return dur is None or CLIP_MIN_S <= dur <= CLIP_MAX_S


def cmd_find_clips(cfg, args):
    for p in podcasts(cfg, args.podcast):
        od = out_dir(cfg, p)
        ep_ids = {e["id"] for e in used_episodes(cfg, p)}
        found = {}
        # 1. YouTube search: guest + show / host names
        rows = read_queries(os.path.join(od, "queries.txt"))
        for ep, guests in rows:
            for q in expand_queries(p, guests):
                data = ytdlp_json(cfg, f"ytsearch{p.get('search_results', 25)}:{q}")
                for e in (data or {}).get("entries", []):
                    if e.get("id") in ep_ids or not ok_length(e) or not (e.get("duration") or 0):
                        continue
                    add(found, f"https://www.youtube.com/watch?v={e['id']}", source="search",
                        account=e.get("channel") or e.get("uploader"), hint_episode=ep, found_by=q)
        log(f"[{p['slug']}] YouTube search: {len(found)} candidates from {len(rows)} episodes")
        # 2. accounts: official shorts, host, fan and multi-podcast clipper accounts,
        #    plus the team's shared list of general fan pages (they post many podcasts)
        auto_kws = [k.lower() for k in p.get("show_names", []) + p.get("hosts", []) + [g for _, gs in rows for g in gs]]
        for acc in all_accounts(cfg, p):
            plat = acc.get("platform") or platform_of(acc["url"])
            if plat == "instagram":
                log(f"[{p['slug']}] {acc['url']}: Instagram accounts can't be listed automatically. Open the profile's "
                    "Reels tab in your browser and copy the links (search-links page explains how).")
                continue
            kws = [k.lower() for k in acc.get("keywords", [])]
            if acc.get("source") == "multi" and not kws:
                kws = auto_kws          # general fan page: keep only posts naming this show, host or a guest
            data = ytdlp_json(cfg, acc["url"], plat, ["--playlist-end", str(acc.get("max_videos", 300))])
            n0 = len(found)
            for e in (data or {}).get("entries", []):
                text = f"{e.get('title') or ''} {e.get('description') or ''}".lower()
                if kws and not any(k in text for k in kws):
                    continue
                if not ok_length(e):
                    continue
                url = e.get("url") or e.get("webpage_url") or ""
                if plat == "youtube" or not url.startswith("http"):
                    url = f"https://www.youtube.com/watch?v={e['id']}" if plat == "youtube" else url
                if not url.startswith("http"):
                    continue
                add(found, url, source=acc.get("source", "fan"), account=acc["url"].rstrip("/").split("/")[-1]
                    if plat != "youtube" else (e.get("channel") or acc["url"]), found_by=acc["url"])
            log(f"[{p['slug']}] {acc['url']}: +{len(found) - n0} candidates"
                + (f" (only posts naming the show, host or a guest)" if kws else ""))
            time.sleep(polite(cfg)["sleep_s"])
        # 3. links you pasted by hand (Instagram reels etc.): url | source | account
        mf = p.get("manual_urls_file")
        if mf and os.path.exists(os.path.join(cfg["_base"], mf)):
            n0 = len(found)
            block_src, block_acct = "manual", None     # a line "## fan some_account" applies to the links below it
            for line in open(os.path.join(cfg["_base"], mf), encoding="utf-8"):
                if line.startswith("## "):
                    words = line[3:].split()
                    block_src = words[0] if words else "manual"
                    block_acct = words[1].lstrip("@") if len(words) > 1 else None
                    continue
                parts = [s.strip() for s in line.split("|")]
                if parts[0].startswith("http"):
                    m = re.search(r"tiktok\.com/@([\w.-]+)", parts[0])
                    acct = parts[2] if len(parts) > 2 and parts[2] else (m.group(1) if m else block_acct)
                    add(found, parts[0], source=(parts[1] if len(parts) > 1 and parts[1] else block_src),
                        account=acct, found_by="manual")
            log(f"[{p['slug']}] manual links: +{len(found) - n0}")
        fan_accts = {(c.get("account") or "").lower() for c in found.values()
                     if c.get("source") in ("fan", "multi") and c.get("account")}
        if len(fan_accts) < MIN_FAN_ACCOUNTS:
            log(f"  ! only {len(fan_accts)} fan/clipper accounts ({sorted(fan_accts)}). Fan pages are a core source: "
                f"find at least {MIN_FAN_ACCOUNTS} (search-links page, part A), or note why this show has fewer.")
        else:
            log(f"[{p['slug']}] fan/clipper accounts with candidates: {len(fan_accts)}")
        save_json(os.path.join(od, "candidates.json"), list(found.values()))
        log(f"[{p['slug']}] {len(found)} candidate clips in total -> candidates.json")


# ----------------------------------------------------------------------------- search-links

# Pasted into the browser console (F12) on a TikTok/Instagram search, tag or profile page.
# It copies every video/reel link on the page, one per line, ready for the manual links file.
COLLECT_JS = ("copy([...new Set([...document.querySelectorAll('a[href*=\"/video/\"],a[href*=\"/reel/\"],"
              "a[href*=\"/p/\"]')].map(a=>a.href.split('?')[0]))].join('\\n'))")


def cmd_search_links(cfg, args):
    """TikTok and Instagram have no search that yt-dlp can use, so search in your own signed-in
    browser: this writes a page of ready-made search links (one set per episode)."""
    from html import escape
    from urllib.parse import quote
    for p in podcasts(cfg, args.podcast):
        od = out_dir(cfg, p)
        rows = read_queries(os.path.join(od, "queries.txt"))
        if not rows:
            sys.exit(f"[{p['slug']}] run 'episodes' and fix queries.txt first")
        titles = {e["id"]: e.get("title") or e["id"] for e in used_episodes(cfg, p)}
        mf = p.get("manual_urls_file") or f"manual_urls_{p['slug']}.txt"
        h = [f"<meta charset='utf-8'><title>Search links: {escape(p.get('name') or p['slug'])}</title>",
             "<style>body{font-family:sans-serif;max-width:900px;margin:2em auto;line-height:1.5}"
             "code{background:#eee;padding:2px 4px;word-break:break-all}a{margin-right:1em}</style>",
             f"<h1>Clip search: {escape(p.get('name') or p['slug'])}</h1>",
             "<ol><li>Be signed in to TikTok and Instagram in this browser.</li>",
             "<li>Open a search link below and scroll down until no new videos load.</li>",
             "<li>Press <b>F12</b>, open the <b>Console</b> tab, paste this line and press Enter "
             "(the first time, Chrome may ask you to type <code>allow pasting</code>):<br>"
             f"<code>{escape(COLLECT_JS)}</code></li>",
             f"<li>All video links on the page are now copied. Paste them at the end of <b>{escape(mf)}</b>, "
             "then do the next search.</li>",
             "<li>Don't worry about wrong videos: clips from other shows just get no match and are dropped.</li>",
             "<li>When done, run <code>find-clips</code> again.</li></ol>",
             "<p>The same console line works on <b>search pages and profile pages</b> on both TikTok and Instagram "
             "(on an Instagram profile, open the <b>Reels</b> tab first).</p>"]
        # Part A: find fan / clipper accounts (required: at least MIN_FAN_ACCOUNTS per podcast)
        names = p.get("show_names", []) + p.get("hosts", [])
        h.append(f"<h2>A. Find fan and clipper accounts (required, at least {MIN_FAN_ACCOUNTS})</h2>"
                 "<p>Open these account searches. A good fan account posts <b>many</b> clips of this show. "
                 "TikTok accounts: add them to <code>accounts</code> in my_config.json (the kit then reads their videos "
                 "automatically). Instagram accounts: open the profile, Reels tab, scroll, copy the links with the "
                 "console line, and paste them into your manual links file. Also look at who is tagged or credited in "
                 "the clips you find in part B. Before pasting a profile's links, write a line <code>## fan account_name</code> "
                 "above them, so the kit knows whose clips they are.</p><p>")
        for n in names:
            h.append(f"{escape(n)}: <a href='https://www.tiktok.com/search/user?q={quote(n)}' target=_blank>TikTok accounts</a>"
                     f"<a href='https://www.tiktok.com/search/video?q={quote(n)}' target=_blank>TikTok videos</a>"
                     f"<a href='https://www.instagram.com/explore/search/keyword/?q={quote(n)}' target=_blank>Instagram</a><br>")
        h.append("</p><h2>B. Search clips per episode (guest names)</h2>")
        for ep, guests in rows:
            h.append(f"<h3>{escape(titles.get(ep, ep))}</h3><p>")
            for q in expand_queries(p, guests):
                h.append(f"{escape(q)}: <a href='https://www.tiktok.com/search/video?q={quote(q)}' target=_blank>TikTok</a>"
                         f"<a href='https://www.instagram.com/explore/search/keyword/?q={quote(q)}' target=_blank>Instagram</a><br>")
            h.append("</p>")
        path = os.path.join(od, "search_links.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(h))
        log(f"[{p['slug']}] wrote {path}: open it in your signed-in browser")


# ----------------------------------------------------------------------------- get-clips

def fetch_clip(cfg, clip, d):
    key = f"{clip['platform']}_{video_key(clip['url'])}"
    tmpl = os.path.join(d, key + ".%(ext)s")
    t0 = time.time()
    r = subprocess.run(ytdlp_base(cfg, clip["platform"]) + ["-f", CLIP_AUDIO, "--no-overwrites",
                       "--write-info-json", "-o", tmpl, clip["url"]],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    info = load_json(os.path.join(d, key + ".info.json"))
    out = dict(clip, download_s=round(time.time() - t0, 1))
    out.pop("error", None)
    if r.returncode != 0 or info is None:
        out["error"] = (r.stderr.strip().splitlines() or ["unknown"])[-1][:200]
        return out
    media = [f for f in glob.glob(os.path.join(d, glob.escape(key) + ".*")) if f.endswith(AUDIO_EXT)]
    up = info.get("upload_date") or (datetime.datetime.fromtimestamp(info["timestamp"], datetime.timezone.utc).strftime("%Y%m%d")
                                     if info.get("timestamp") else None)
    out.update({
        "id": info.get("id"), "file": os.path.basename(media[0]) if media else None,
        "title": info.get("title") or (info.get("description") or "")[:120],
        "description": (info.get("description") or "")[:500],
        "duration": info.get("duration"),
        "account": info.get("uploader") or info.get("channel") or clip.get("account"),
        "account_id": info.get("uploader_id") or info.get("channel_id"),
        "account_name": info.get("channel") or info.get("uploader"),
        "followers": info.get("channel_follower_count"),
        "views": info.get("view_count"), "likes": info.get("like_count"),
        "comments": info.get("comment_count"), "reposts": info.get("repost_count"),
        "saves": info.get("save_count"), "upload_date": up,
        "audio_track": info.get("format_note"), "dubbed_audio": dubbed(info),
        "has_ar_captions": any(k.startswith("ar") for k in (info.get("subtitles") or {})),
        "metadata_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    if not out["file"]:
        out["error"] = "no audio file after download"
    return out


def cmd_get_clips(cfg, args):
    for p in podcasts(cfg, args.podcast):
        od, d = out_dir(cfg, p), cache_dir(cfg, p, "clips")
        cands = load_json(os.path.join(od, "candidates.json"))
        if cands is None:
            sys.exit(f"[{p['slug']}] run find-clips first")
        meta_path = os.path.join(od, "clips_meta.json")
        done = {c["url"]: c for c in load_json(meta_path, [])}
        todo = [c for c in cands if c["url"] not in done or "error" in done[c["url"]]]
        log(f"[{p['slug']}] {len(todo)} clips to download ({len(cands) - len(todo)} already done)")
        pol = polite(cfg)

        def job(c):
            r = fetch_clip(cfg, c, d)
            time.sleep(pol["sleep_s"])
            return r
        with ThreadPoolExecutor(pol["workers"]) as pool:
            for i, c in enumerate(pool.map(job, todo), 1):
                done[c["url"]] = c
                log(f"  {i}/{len(todo)} {'ok  ' if 'error' not in c else 'FAIL'} {c['url']}"
                    + (f"  ({c['error'][:80]})" if "error" in c else ""))
                if i % 20 == 0:
                    save_json(meta_path, list(done.values()))
        save_json(meta_path, list(done.values()))
        fails = [c for c in done.values() if "error" in c]
        blocked = [c for c in fails if re.search(r"429|rate|login|cookies|blocked|403", c["error"], re.I)]
        log(f"[{p['slug']}] downloaded {len(done) - len(fails)}, failed {len(fails)}")
        if len(blocked) > 5:
            log("  ! Many failures look like blocking or login problems. Stop for a few hours, "
                "check your cookies, then run get-clips again (it only retries the failed ones).")


# ----------------------------------------------------------------------------- match

def cmd_match(cfg, args):
    import match
    import run_test
    for p in podcasts(cfg, args.podcast):
        od = out_dir(cfg, p)
        ed, cd = cache_dir(cfg, p, "episodes"), cache_dir(cfg, p, "clips")
        meta = load_json(os.path.join(od, "clips_meta.json"))
        if meta is None:
            sys.exit(f"[{p['slug']}] run get-clips first")
        if not glob.glob(os.path.join(ed, "*.npy")):
            sys.exit(f"[{p['slug']}] no episode fingerprints, run get-episodes first")
        eps = match.Episodes(ed)
        res_path = os.path.join(od, "results.json")
        old = {c["url"]: c for c in (load_json(res_path, {}) or {}).get("clips", [])}
        results = []
        for i, c in enumerate(meta, 1):
            if c.get("error") or not c.get("file"):
                results.append({**c, "status": "download_failed"})
                continue
            prev = old.get(c["url"])
            if prev and prev.get("status") != "download_failed" and prev.get("n_episodes") == len(eps.fps) \
                    and not args.redo:
                results.append({**c, **{k: prev[k] for k in ("status", "match_s", "clip_dur", "pieces",
                                                             "kept", "cold_open", "n_episodes")}})
                continue
            t0 = time.time()
            r = match.match_clip(eps, os.path.join(cd, c["file"]))
            status, keep, cold = run_test.classify(r)
            results.append({**c, "status": status, "match_s": round(time.time() - t0, 1),
                            "clip_dur": r["clip_dur"], "pieces": r["pieces"], "kept": keep,
                            "cold_open": cold, "n_episodes": len(eps.fps)})
            log(f"  {i}/{len(meta)} {status:15s} {c['platform']:9s} {c['url']}")
        moments = dedupe(results, run_test.overlap)
        save_json(res_path, {"clips": results, "moments": moments})
        counts = {}
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        log(f"[{p['slug']}] {counts} -> {len(moments)} distinct moments -> results.json")


def dedupe(results, overlap):
    """Same episode and >50% overlap = the same moment (same rule as ammar's run_test.py)."""
    moments = []
    for r in results:
        for p in r.get("kept", []):
            acct = str(r.get("account_id") or r.get("account"))
            for m in moments:
                if m["ep"] == p["ep"] and overlap(m, p) > 0.5:
                    m["uploads"].append(r["url"])
                    if acct not in m["uploaders"]:
                        m["uploaders"].append(acct)
                    if r["platform"] not in m["platforms"]:
                        m["platforms"].append(r["platform"])
                    break
            else:
                moments.append({"ep": p["ep"], "ep_start": p["ep_start"], "ep_end": p["ep_end"],
                                "uploads": [r["url"]], "platforms": [r["platform"]], "uploaders": [acct]})
    return moments


# ----------------------------------------------------------------------------- spotcheck

def cmd_spotcheck(cfg, args):
    import spotcheck
    for p in podcasts(cfg, args.podcast):
        od = out_dir(cfg, p)
        ed, cd = cache_dir(cfg, p, "episodes"), cache_dir(cfg, p, "clips")
        res = load_json(os.path.join(od, "results.json"))
        if res is None:
            sys.exit(f"[{p['slug']}] run match first")
        pairs = [(c, k) for c in res["clips"] for k in c.get("kept", [])]
        rng = random.Random(f"{p['slug']}-{len(pairs)}")
        pick = rng.sample(pairs, min(args.n, len(pairs)))
        rows = []
        for c, k in pick:
            ep_file = [f for f in glob.glob(os.path.join(ed, glob.escape(k["ep"]) + ".*")) if f.endswith(AUDIO_EXT)][0]
            mid = (k["clip_start"] + k["clip_end"]) / 2
            corr, lag = spotcheck.waveform_check(os.path.join(cd, c["file"]), ep_file, mid - 5, mid - 5 + k["shift"])
            rows.append({"clip": c["url"], "clip_title": c.get("title"),
                         "episode_link": f"https://www.youtube.com/watch?v={k['ep']}&t={int(k['ep_start'])}s",
                         "clip_from_s": round(k["clip_start"], 1), "ep_start": k["ep_start"], "ep_end": k["ep_end"],
                         "auto_corr": None if corr is None else round(corr, 2)})
        old_answers = read_spot_answers(os.path.join(od, "spotcheck.md"))
        lines = [f"# Spot-check: {p['slug']} ({len(rows)} random matches of {len(pairs)})", "",
                 "For each row: open the clip, then the episode link (it starts at the matched second).",
                 "Listen ~15 s of both. Same words? Write yes/no in the last column.",
                 "auto = independent audio test (above 0.5 = clearly the same; low can also mean the",
                 "clipper added loud music, so just listen).", "",
                 "| # | clip | episode at matched second | clip starts at | auto | same? (you) |",
                 "|---|---|---|---|---|---|"]
        for i, r in enumerate(rows, 1):
            lines.append(f"| {i} | [{(r['clip_title'] or 'clip')[:40]}]({r['clip']}) | [{fmt(r['ep_start'])}–"
                         f"{fmt(r['ep_end'])}]({r['episode_link']}) | {r['clip_from_s']} s | {r['auto_corr']} | "
                         f"{old_answers.get((r['clip'], r['episode_link']), '')} |")
        lines += ["", "Rule: all 10 must be 'yes'. One 'no' = stop and send this file to ammar."]
        with open(os.path.join(od, "spotcheck.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        save_json(os.path.join(od, "spotcheck.json"), rows)
        log(f"[{p['slug']}] wrote {os.path.join(od, 'spotcheck.md')}: open it and listen")


def read_spot_answers(path):
    """The teammate's yes/no answers in an existing spotcheck.md, keyed by (clip link, episode link)."""
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        links = re.findall(r"\]\((https?://[^)]+)\)", line)
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(links) >= 2 and cells and cells[-1]:
            out[(links[0], links[1])] = cells[-1]
    return out


def fmt(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


# ----------------------------------------------------------------------------- package

DROP_KEYS = {"file", "chunks"}


def compute_engagement(cfg, p, res):
    """Views/likes relative to each account (kit/engagement.py, same code as ammar's run)."""
    import engagement
    od, cd = out_dir(cfg, p), cache_dir(cfg, p, "clips")
    tmp = os.path.join(od, "results_abs.json")
    clips = [dict(c, file=os.path.join(cd, c["file"])) if c.get("file") else c for c in res["clips"]]
    save_json(tmp, {"clips": clips, "moments": res["moments"]})
    try:
        engagement.main(tmp)
        rows = load_json(os.path.join(od, "results_abs_engagement.json"), [])
        os.replace(os.path.join(od, "results_abs_engagement.json"), os.path.join(od, "engagement.json"))
    finally:
        os.remove(tmp)
    return rows


def cmd_package(cfg, args):
    import match
    import run_test
    share = os.path.join(cfg["_base"], "output", "share")
    for p in podcasts(cfg, args.podcast):
        od = out_dir(cfg, p)
        res = load_json(os.path.join(od, "results.json"))
        if res is None:
            sys.exit(f"[{p['slug']}] run match first")
        spot = load_json(os.path.join(od, "spotcheck.json"))
        engagement = compute_engagement(cfg, p, res)
        eps = load_json(os.path.join(od, "episodes.json"))
        pkg = {
            "schema": SCHEMA, "kit_version": KIT_VERSION, "person": cfg["person"],
            "created": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "podcast": {k: p.get(k) for k in ("slug", "name", "channel_url", "show_names", "hosts")},
            "settings": {"min_agree": match.MIN_AGREE, "chunk_s": match.CHUNK_S,
                         "min_piece_s": run_test.MIN_PIECE, "max_piece_s": run_test.MAX_PIECE,
                         "intro_s": run_test.INTRO_S, "jump_cut_gap_s": run_test.JUMP_CUT_GAP},
            "episodes": [e for e in eps if e.get("use")],
            "accounts": p.get("accounts", []),
            "clips": [{k: v for k, v in c.items() if k not in DROP_KEYS} for c in res["clips"]],
            "moments": res["moments"],
            "fan_accounts": sorted({str(c.get("account")) for c in res["clips"] if c.get("source") in ("fan", "multi")}),
            "spotcheck": spot,
            "engagement": engagement,
        }
        os.makedirs(share, exist_ok=True)
        path = os.path.join(share, f"{cfg['person']}__{p['slug']}.json")
        save_json(path, pkg)
        kept = sum(1 for c in res["clips"] if c.get("kept"))
        log(f"[{p['slug']}] {len(res['clips'])} candidates, {kept} kept clips, {len(res['moments'])} moments")
        log(f"  -> send this file to ammar: {path}")
        if not spot:
            log("  ! you have not run spotcheck yet for this podcast")


# ----------------------------------------------------------------------------- main

# ----------------------------------------------------------------------------- stage1

STAGE1_FILES = ("episode.json", "transcript.json", "speakers.json", "voice.json", "events.json")


def stage1_settings(cfg):
    """The "stage1" block of the config, with defaults. Paths are relative to the config file."""
    s = {"root": "stage1_out", "team_repo": os.path.dirname(HERE), "python": "", "env_file": "",
         "language": "ar", "which": "matched", **cfg.get("stage1", {})}
    s = {k: v for k, v in s.items() if not k.startswith("_")}
    for k in ("root", "team_repo", "python", "env_file"):
        if s[k]:
            s[k] = os.path.normpath(os.path.join(cfg["_base"], s[k]))
    if not s["python"]:
        venv = os.path.join(s["team_repo"], ".venv", "Scripts" if os.name == "nt" else "bin",
                            "python.exe" if os.name == "nt" else "python")
        s["python"] = venv if os.path.exists(venv) else sys.executable
    if not s["env_file"]:
        s["env_file"] = os.path.join(s["team_repo"], ".env")
    return s


def read_env_file(path):
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def stage1_episodes(cfg, p, which):
    """Episodes to run Stage 1 on: (id, audio file). "matched" = only episodes with at least one matched
    clip moment (results.json); "all" = every episode whose audio we have."""
    d = p.get("episode_audio_dir")
    d = os.path.normpath(os.path.join(cfg["_base"], d)) if d else cache_dir(cfg, p, "episodes")
    audio = {}
    for f in sorted(glob.glob(os.path.join(d, "*"))):
        stem, ext = os.path.splitext(os.path.basename(f))
        if ext in AUDIO_EXT and not stem.endswith(".info"):
            audio.setdefault(stem, f)
    if which == "all":
        return sorted(audio.items())
    res_file = p.get("results_file")
    res_file = os.path.join(cfg["_base"], res_file) if res_file else os.path.join(out_dir(cfg, p), "results.json")
    res = load_json(res_file)
    if res is None:
        sys.exit(f"[{p['slug']}] no {res_file}: run 'match' first, or set \"which\": \"all\" in the stage1 config")
    eps = sorted({m["ep"] for m in res.get("moments", [])})
    missing = [e for e in eps if e not in audio]
    if missing:
        log(f"[{p['slug']}] ! no audio file for {len(missing)} matched episodes: {', '.join(missing)}")
    return [(e, audio[e]) for e in eps if e in audio]


def stage1_done(root, ep):
    return all(os.path.exists(os.path.join(root, ep, "stage1", f)) for f in STAGE1_FILES)


def stage1_command(s, p, ep, audio):
    cmd = [s["python"], "-m", "app.run", "--file", audio, "--id", ep, "--out", s["root"],
           "--language", s["language"]]
    n = p.get("speakers_by_episode", {}).get(ep, p.get("speakers"))
    if n:
        cmd += ["--speakers", str(int(n))]
    return cmd


def cmd_stage1(cfg, args):
    """Run the team's Stage 1 on whole episodes. Writes <root>/<episode_id>/stage1/. Resumable:
    finished episodes are skipped (unless --redo); every run is logged with its time in <root>/stage1_log.jsonl."""
    s = stage1_settings(cfg)
    if not os.path.exists(os.path.join(s["team_repo"], "app", "run.py")):
        sys.exit(f"stage1: team code not found in {s['team_repo']} (set stage1.team_repo in the config)")
    env = {**os.environ, **read_env_file(s["env_file"]), "PYTHONIOENCODING": "utf-8"}
    if not env.get("GROQ_API_KEY"):
        sys.exit(f"stage1: GROQ_API_KEY is empty. Put YOUR OWN free Groq key in {s['env_file']} (see README).")
    if not env.get("HF_TOKEN") and not env.get("PYANNOTEAI_API_KEY"):
        log("stage1: ! no HF_TOKEN or PYANNOTEAI_API_KEY: speaker labels will fail (see README).")
    os.makedirs(s["root"], exist_ok=True)
    log_path = os.path.join(s["root"], "stage1_log.jsonl")
    todo = []
    for p in podcasts(cfg, args.podcast):
        for ep, audio in stage1_episodes(cfg, p, s["which"]):
            if stage1_done(s["root"], ep) and not args.redo:
                continue
            todo.append((p, ep, audio))
    log(f"stage1: {len(todo)} episodes to run -> {s['root']}")
    failed = 0
    for i, (p, ep, audio) in enumerate(todo, 1):
        cmd = stage1_command(s, p, ep, audio)
        log(f"[{p['slug']}] {i}/{len(todo)} Stage 1 on {ep} ...")
        os.makedirs(os.path.join(s["root"], ep), exist_ok=True)
        t0 = time.time()
        with open(os.path.join(s["root"], ep, "stage1_run.log"), "w", encoding="utf-8") as lf:
            r = subprocess.run(cmd, cwd=s["team_repo"], env=env, stdout=lf, stderr=subprocess.STDOUT)
        secs = round(time.time() - t0, 1)
        ok = r.returncode == 0 and stage1_done(s["root"], ep)
        failed += not ok
        row = {"podcast": p["slug"], "episode": ep, "seconds": secs, "ok": ok, "returncode": r.returncode,
               "language": s["language"], "speakers": cmd[cmd.index("--speakers") + 1] if "--speakers" in cmd else None,
               "person": cfg["person"], "finished": datetime.datetime.now().isoformat(timespec="seconds")}
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        log(f"   {'done' if ok else 'FAILED'} in {secs:.0f} s" + ("" if ok else f" (see {ep}/stage1_run.log)"))
    log(f"stage1: finished. {len(todo) - failed} ok, {failed} failed. Times: {log_path}")


STEPS = {"check": cmd_check, "episodes": cmd_episodes, "get-episodes": cmd_get_episodes,
         "search-links": cmd_search_links, "find-clips": cmd_find_clips, "get-clips": cmd_get_clips, "match": cmd_match,
         "spotcheck": cmd_spotcheck, "package": cmd_package, "upgrade": cmd_upgrade, "stage1": cmd_stage1}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=list(STEPS))
    ap.add_argument("config")
    ap.add_argument("--podcast", help="run for this podcast slug only")
    ap.add_argument("--redo", action="store_true", help="redo this step even if it was done")
    ap.add_argument("-n", type=int, default=10, help="spotcheck: how many matches to check")
    args = ap.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config(args.config)
    STEPS[args.step](cfg, args)
    for p in podcasts(cfg, args.podcast):          # remember which kit version made this output
        if args.step in STEP_ORDER and os.path.isdir(out_dir(cfg, p)):
            mark_done(cfg, p, args.step)


if __name__ == "__main__":
    main()
