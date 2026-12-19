"""Options 2 and 3: a prompted LLM scores the windows (few-shot = with examples, zero-shot = without).

The LLM reads the transcript in blocks of ~5 minutes (one call scores ~20 windows, so a 70-minute
episode is ~14 calls instead of ~280). Each window is named W01, W02 ... and defined by its first
and last sentence id; the model answers {"scores": [{"window": "W01", "score": 0-100}, ...]}.
Code checks every window id. A window the model skipped gets the score of its nearest scored
neighbour in the block (neighbours share 45 of their 60 seconds) and is counted in the log.

Few-shot examples come ONLY from the training episodes of the fold where the episode is a test
episode, so no option ever sees a test episode's labels.

All model calls go through app.llm (the only place that calls a model). The Ollama fallback is
switched off for these runs so one option is never a mix of two models; when the free quota ends
the run stops, keeps every finished block in its cache, and resumes where it stopped.
"""
import json
import os
import random

from pydantic import BaseModel, Field

SYSTEM = """You help a team find moments in a long podcast episode (Egyptian Arabic mixed with English) that a human clipper would cut into a short standalone video for TikTok, Reels or Shorts (30 seconds to 3 minutes).

You get part of the transcript, one line per sentence: [sentence id | mm:ss | speaker] text. Sound events appear as lines like [laughter] or [music]. Then you get a list of 60-second windows W01, W02, ..., each given by its first and last sentence id. Windows overlap.

For EVERY window give a score from 0 to 100: how likely is it that a human clipper would choose a clip that mostly covers this window.
- High: a strong story, a punchline or funny exchange, an emotional or surprising statement, a bold opinion, or a useful insight that makes sense on its own.
- Low: filler, greetings, intro or outro, ads or sponsor reads, small talk, logistics, or talk that only makes sense with earlier context.

Answer with JSON only, no other text: {"scores": [{"window": "W01", "score": 40}, ...]}"""


class WindowScore(BaseModel):
    window: str
    score: int = Field(ge=0, le=100)


class BlockScores(BaseModel):
    scores: list[WindowScore] = []


def mmss(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


def transcript_lines(s1, start, end):
    """Sentences and laughter/music events between start and end, in time order."""
    items = [(s["start"], f"[{s['sentence_id']} | {mmss(s['start'])} | {s.get('speaker_id') or '?'}] {s['text']}")
             for s in s1.sentences_between(start, end)]
    items += [(e["start"], f"[{e['type']}]") for e in s1.events
              if e["type"] in ("laughter", "music") and e["end"] > start and e["start"] < end]
    return [line for _, line in sorted(items, key=lambda x: x[0])]


def blocks(windows, block_s):
    """Group window indexes by block: windows whose start falls in [b, b + block_s)."""
    out = {}
    for i, w in enumerate(windows):
        out.setdefault(int(w["start"] // block_s), []).append(i)
    return [out[k] for k in sorted(out)]


def example_text(win, max_chars=900):
    text = win["text"].strip() or "(no speech)"
    return text if len(text) <= max_chars else text[:max_chars] + " ..."


def pick_examples(windows_by_ep, labels, train_eps, n_pos, n_neg, seed):
    """Positives with the highest weight (more uploaders first), negatives at random, all from train episodes."""
    pos, neg = [], []
    for ep in sorted(train_eps):
        for w in windows_by_ep[ep]:
            lab = labels.get((ep, round(w["start"], 3)))
            if lab and w["text"].strip():
                (pos if lab[0] == 1 else neg).append((lab[1], ep, w))
    rng = random.Random(seed)
    rng.shuffle(pos)
    pos.sort(key=lambda x: -x[0])
    chosen_pos, used = [], set()
    for _, ep, w in pos:                    # at most one positive per moment-ish (different episodes first)
        if ep in used and len(used) < len({e for _, e, _ in pos}):
            continue
        chosen_pos.append(w)
        used.add(ep)
        if len(chosen_pos) == n_pos:
            break
    rng.shuffle(neg)
    ex = [(w, True) for w in chosen_pos] + [(w, False) for _, _, w in neg[:n_neg]]
    rng.shuffle(ex)
    return ex


def build_prompt(s1, windows, idx, context_s, examples=None):
    first, last = windows[idx[0]], windows[idx[-1]]
    lines = transcript_lines(s1, max(0.0, first["start"] - context_s), last["end"])
    names, wlines = {}, []
    for n, i in enumerate(idx, 1):
        w = windows[i]
        if not w["sentence_ids"]:
            continue
        name = f"W{n:02d}"
        names[name] = i
        wlines.append(f"{name}: {w['sentence_ids'][0]} to {w['sentence_ids'][-1]} ({mmss(w['start'])}-{mmss(w['end'])})")
    parts = []
    if examples:
        parts.append("Examples of 60-second windows from OTHER episodes of this podcast, and whether a human "
                     "clipper cut a clip there:")
        for k, (w, chosen) in enumerate(examples, 1):
            parts.append(f"--- Example {k}: {'CLIPPED (a clipper chose this)' if chosen else 'NOT CLIPPED'}\n"
                         f"{example_text(w)}")
        parts.append("--- End of examples.\n")
    parts.append("Transcript:\n" + "\n".join(lines))
    parts.append("Windows to score:\n" + "\n".join(wlines))
    parts.append(f"Score all {len(names)} windows.")
    return "\n\n".join(parts), names


def fill_scores(windows, idx, names, answer):
    """{window index: score 0..1}. Unknown ids ignored; skipped windows take the nearest scored neighbour."""
    got = {names[s.window]: s.score / 100.0 for s in answer.scores if s.window in names}
    out, missing = {}, 0
    for i in idx:
        if i in got:
            out[i] = got[i]
        elif got:
            out[i] = got[min(got, key=lambda j: (abs(j - i), j))]
            missing += windows[i]["sentence_ids"] != []
        else:
            out[i] = 0.0
            missing += windows[i]["sentence_ids"] != []
    return out, missing


def score_episode(ep, s1, windows, cache_dir, block_s, context_s, examples=None, call=None, log=print):
    """Score every window of one episode; finished blocks are cached in cache_dir/<ep>/."""
    from app import llm
    # role "scorer": can have its own model (CLIX_SCORER_OLLAMA_MODEL / CLIX_SCORER_GEMINI_MODEL);
    # default = the main model (gemma4:e4b on the laptop)
    call = call or (lambda prompt: llm.call_model(prompt, BlockScores, system=SYSTEM,
                                                  config=llm.LLMConfig.from_env(role="scorer")))
    os.makedirs(os.path.join(cache_dir, ep), exist_ok=True)
    scores, missing_total, failed = {}, 0, 0
    for idx in blocks(windows, block_s):
        path = os.path.join(cache_dir, ep, f"{int(windows[idx[0]]['start'])}.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                cached = json.load(f)
            scores.update({int(k): v for k, v in cached["scores"].items()})
            missing_total += cached.get("missing", 0)
            continue
        prompt, names = build_prompt(s1, windows, idx, context_s, examples)
        if not names:                       # a block with no speech at all
            got, missing = {i: 0.0 for i in idx}, 0
            model = None
        else:
            try:
                answer = call(prompt)
            except llm.LLMRateLimitError:
                raise                       # quota ended: stop, the cache keeps what is done
            except llm.LLMError as err:     # one bad block must not stop the episode
                log(f"  {ep} block at {windows[idx[0]]['start']:.0f}s failed: {str(err)[:200]}")
                failed += 1
                continue
            got, missing = fill_scores(windows, idx, names, answer)
            model = llm.last_model()
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"model": model, "missing": missing, "scores": got}, f)
        scores.update(got)
        missing_total += missing
    return scores, missing_total, failed
