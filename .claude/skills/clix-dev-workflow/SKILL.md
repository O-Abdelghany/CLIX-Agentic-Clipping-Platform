---
name: clix-dev-workflow
description: Use whenever working on CLIX code: planning a feature, writing or fixing pipeline stages (ingest, transcription, pitch, clip builder, evaluator, render), debugging, reviewing before a commit, or explaining the architecture for the graduation defense.
---

# CLIX development workflow

Project context, architecture and rules are in `CLAUDE.md` at the repo root; the build plan is in `docs/plan.md`. Read them before changing code.

## Workflow for any code change
1. **Plan.** If the Superpowers plugin is installed, use its brainstorming and writing-plans skills. Otherwise write a short plan: goal, files touched, how it will be checked. Ask at most one question; otherwise state the assumption.
2. **Write the least code.** If Ponytail is installed, follow it. Otherwise climb the same ladder: does this already exist in the repo? Does the standard library or an installed package do it? What is the smallest change? Keep the team's existing approach instead of rewriting.
3. **Test.** Add `unittest` tests under `tests/`, in the style of `tests/test_pitch.py`: synthetic inputs with known answers (a fake transcript with known topic boundaries, a short generated video for render). Mock network calls (Groq, yt-dlp) so tests run offline.
4. **Review.** If Open Code Review is installed, run `ocr review` on the diff (or `/ponytail-review`). Otherwise check the diff yourself for: secrets in code, unhandled API errors and rate limits, broken stage contracts, Arabic text handling (UTF-8, right-to-left captions).
5. **Verify.** Run the tests and run the changed stage on a sample from `test videos input/`. Report what actually happened, not what should happen.
6. **Explain.** The team are students learning as they build. Say what changed, why, how to test it, and one question an examiner might ask about it. Use simple English and explain new terms briefly.

## Stage contract rules
- A stage adds fields to the Shared Timeline; it never deletes or rewrites another stage's fields.
- Times are seconds (float) from the start of the source video.
- Parse LLM output as JSON and validate it. On failure, retry once, then record a stage error instead of crashing the job.
- The evaluator (S5) must not see the clip builder's (S4) scores, so it judges independently. Prefer a different model or prompt for S5.
- Keep claims honest: pitch variation is a delivery measurement, not an engagement or emotion score. Long silence is trimmed, not a reason to reject a clip.

## Defense mode
When asked to explain the architecture for slides or the defense: if the Floorplan plugin is installed, generate a floorplan of the repo and use it. Otherwise draw the stage diagram from `app/graph/graph.py` and the files under `app/`.
