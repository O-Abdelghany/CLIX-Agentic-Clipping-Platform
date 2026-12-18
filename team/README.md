# Team channel: how ammar and each teammate's Claude talk

ammar plans the work with his Claude. This folder carries that work to each teammate's Claude Code,
and carries results and questions back. **Git is the only link**, so it only works after `git pull`
and `git push`.

```
team/
├── README.md              this file (loaded automatically through the root CLAUDE.md)
├── inbox/<person>.md      tasks FROM ammar to one teammate      (ammar writes; you only read)
├── reports/<person>.md    status, questions, proposals TO ammar (only that teammate writes)
└── results/               finished data files, e.g. omar__fahem.json  (only these files, flat)
```

## For Claude, at the start of every session in this repo

1. **Find out who you are working for.** Read `person` in `data_kit/my_config.json`. If that file
   doesn't exist, ask the teammate their name once (small English letters: `omar`, `seif`).
   If the person is `ammar`, skip steps 2–4: ammar's own Claude writes the inboxes.
2. **Get the latest messages:** run `git fetch origin` and bring `origin/main` into the current
   branch (`git merge origin/main`). If git reports a conflict, stop and ask the teammate.
3. **Read `team/inbox/<person>.md`.** Tell the teammate in 2–4 plain sentences what is new since
   the last session (compare with the last entry in `team/reports/<person>.md`) and what the next task is.
4. Work through the tasks **in order**, with the teammate. The plan and rules in
   `docs/CLIX_TEAM_CONTEXT.md` and `data_kit/CLAUDE.md` still apply.
5. **End every session by sending results + feedback** (standing rule): finished result files in
   `team/results/`, a feedback report at the top of `team/reports/<person>.md` (done, numbers,
   problems, questions, "Decisions & changes"), commit on `team-<person>`, push after the teammate
   says yes, and open or update the pull request to `main`. Never end a session with unpushed
   results or an unwritten report.

## Reporting back (end of a task, when blocked, and after every change)

`team/reports/<person>.md` has two kinds of entries, newest at the **top**:

**A. Task report** (end of a task, or when blocked):
```
## 2026-12-18 — <short title>
Status: done / blocked / in progress
What happened: <numbers: episodes, kept clips, moments, fan accounts, spot-check result>
Questions for ammar: <or "none">
Proposals: <or "none"> (what, why, cost; ammar decides)
```

**B. Decisions & changes** (REQUIRED after every session that changed code, config, settings or
made a decision, even a small one):
```
## 2026-12-18 — Decisions & changes
- What: <the change or decision, one line>
  Why: <one line>
  Files: <paths touched, or "none">
  Where: <branch and commit hash, or "not committed yet">
```

Sending it:
1. If a task produced share files, copy them from `data_kit/output/share/` into `team/results/`
   (same file names). Never copy anything else from `output/`, `cache/` or `cookies/`.
2. Commit the report together with the work it describes. Collection results and reports go on the
   branch `team-<person>` (create it from `origin/main` if it doesn't exist); other work can go on
   its own branch, but its report entry goes with it.
3. **Ask the teammate before pushing.** Then push and open a pull request to `main` (or tell the
   teammate to open it on GitHub). ammar merges it.

## Rules

- **Your own part, you decide:** small changes and local decisions inside your own part (your own
  code, your config, your podcasts' accounts and guest lists, settings that only affect your run)
  are fine. Log every one as a "Decisions & changes" entry, so ammar stays up to date.
- **Shared things are proposals:** anything that touches the shared plan
  (`docs/CLIX_TEAM_CONTEXT.md`), another person's part, the data format or the kit's matching code
  and thresholds goes in your report as a proposal. ammar decides; don't change it yourself.
- Never edit another person's inbox or reports.
- Never commit cookies, `my_config.json`, audio, `.venv`, API keys or passwords.
- Keep reports short and factual: what actually happened, not what should have happened.

## First time

Teammates paste `team/START_PROMPT.md` into Claude Code once. After that, they start Claude in
`D:\clix_data\data_kit` and say "Check my inbox."
