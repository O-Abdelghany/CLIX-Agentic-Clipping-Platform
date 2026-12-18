"""Decide which parts of each episode to download and run Stage 1 on.

- mixed, clip sections: ~15 min (section_s) centred on each moment, clamped to the episode,
  and merged when they overlap or nearly touch (gap < section_merge_gap_s).
  The non-clip parts of these sections give the NEARBY negatives.
- stage1_scope "whole" (DEFAULT, ammar 2026-12-18): every episode is one section from 0 to the
  end, named by its episode id, so Stage 1 output sits at <root>/<episode_id>/stage1/ like
  data/episodes/<id>/stage1/. Reasons: the model must learn to reject ordinary parts (intros,
  small talk) it will see at run time; training then matches production; one simple rule.
  stage1_scope "mixed" is the fallback if Stage 1 time is too slow:
- mixed, whole episode: if the clip sections would cover >= whole_episode_if_cover of the episode
  (dense clips, e.g. Ma3 Kamel), the episode becomes ONE section from 0 to the end, with no
  random sections. Sections would save little there, and a whole file is simpler.
- mixed, random sections: shorter pieces (random_section_s) placed at random elsewhere in the
  same episode, at least random_min_gap_s away from any clip section. They give the
  RANDOM negatives. Their total length ~= random_ratio x the nearby negative time,
  so negatives come about half nearby and half random.
The random choice uses a fixed seed per episode, so the plan is the same on every run.
"""
import hashlib
import random


def _seed(seed, *parts):
    h = hashlib.sha1("|".join(map(str, (seed,) + parts)).encode("utf-8")).hexdigest()
    return int(h[:12], 16)


def _clamp_section(mid, length, duration):
    start = mid - length / 2
    if duration is not None:
        start = min(start, duration - length)
    start = max(0.0, start)
    end = start + length
    if duration is not None:
        end = min(end, duration)
    return start, end


def merge_spans(spans, gap):
    out = []
    for s, e in sorted(spans):
        if out and s - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def _covered(spans, a, b):
    """Seconds of [a, b] covered by (non-overlapping) spans."""
    return sum(max(0.0, min(b, e) - max(a, s)) for s, e in spans)


def section_id(ep, start, end):
    return f"{ep}__{int(round(start))}-{int(round(end))}"


def _random_sections(ep, duration, blocked, n, length, gap, seed):
    """Place n sections of `length` in free time (not within `gap` of a blocked span, not overlapping each other)."""
    rng = random.Random(_seed(seed, ep, "random"))
    taken = [(s - gap, e + gap) for s, e in blocked]
    free = []                                   # free intervals where a section START may go
    cursor = 0.0
    for s, e in merge_spans(taken, 0.0) + [(duration, duration)]:
        if s - length >= cursor:
            free.append((cursor, s - length))
        cursor = max(cursor, e)
    out = []
    for _ in range(n):
        free = [(a, b) for a, b in free if b >= a]
        total = sum(b - a for a, b in free)
        if not free:
            break
        x = rng.uniform(0, total) if total > 0 else 0.0
        for a, b in free:
            if x <= b - a:
                start = a + x
                break
            x -= b - a
        out.append((start, start + length))
        new_free = []
        for a, b in free:                       # remove starts that would overlap the new section
            for piece in ((a, min(b, start - length)), (max(a, start + length), b)):
                if piece[1] >= piece[0]:
                    new_free.append(piece)
        free = new_free
    return sorted(out)


def plan_sections(episodes, moments, cfg):
    """Return (sections sorted by podcast/episode/start, per-episode stats)."""
    by_ep, stats = {}, {}
    for m in moments:
        by_ep.setdefault((m["podcast"], m["ep"]), []).append(m)
    sections = []
    for key in sorted(by_ep):
        podcast, ep = key
        ms = by_ep[key]
        duration = (episodes.get(key) or {}).get("duration")
        clip_spans = merge_spans([(m["start"], m["end"]) for m in ms], 0.0)
        raw = [_clamp_section((m["start"] + m["end"]) / 2, max(cfg["section_s"], m["end"] - m["start"] + 120),
                              duration) for m in ms]
        clip_secs = merge_spans(raw, cfg["section_merge_gap_s"])
        whole = bool(duration) and (cfg["stage1_scope"] == "whole" or
                                    sum(e - s for s, e in clip_secs) >= cfg["whole_episode_if_cover"] * duration)
        if whole:                                   # clips everywhere: one section = the whole episode
            clip_secs = [(0.0, duration)]
        nearby_neg = sum((e - s) - _covered(clip_spans, s, e) for s, e in clip_secs)
        rand = []
        if duration and not whole:
            n = round(cfg["random_ratio"] * nearby_neg / cfg["random_section_s"])
            rand = _random_sections(ep, duration, clip_secs, n, cfg["random_section_s"],
                                    cfg["random_min_gap_s"], cfg["seed"])
        stats[f"{podcast}/{ep}"] = {
            "duration": duration, "clip_section_s": round(sum(e - s for s, e in clip_secs), 1),
            "nearby_negative_s": round(nearby_neg, 1),
            "random_target_s": 0.0 if whole else round(cfg["random_ratio"] * nearby_neg, 1),
            "random_placed_s": round(sum(e - s for s, e in rand), 1), "whole": whole}
        for kind, spans in (("whole" if whole else "clip", clip_secs), ("random", rand)):
            for s, e in spans:
                s, e = round(s, 2), round(e, 2)
                sections.append({
                    "section_id": ep if whole else section_id(ep, s, e), "podcast": podcast, "ep": ep, "kind": kind,
                    "start": s, "end": e, "duration": round(e - s, 2),
                    "n_moments": sum(1 for m in ms if m["start"] < e and m["end"] > s),
                    "url": f"https://www.youtube.com/watch?v={ep}",
                })
    sections.sort(key=lambda r: (r["podcast"], r["ep"], r["start"]))
    return sections, stats


def hms(t):
    t = int(round(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"
