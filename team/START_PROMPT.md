# Start prompt for Omar and Seif (paste into Claude Code once)

Open PowerShell anywhere, run `claude`, and paste the block below. Fill in the two `[...]` parts.

```
I'm [Omar / Seif] from the CLIX team. From now on, our team GitHub repo is the link between me and
ammar's Claude: ammar's tasks for me arrive in the repo, and I send results and questions back
through it. Please set this up and start my tasks:

1. If D:\clix_data doesn't exist, clone https://github.com/O-Abdelghany/CLIX-Agentic-Clipping-Platform.git
   into D:\clix_data (if git is missing, ask me before installing it with winget).
   If it exists, go there, switch to main and pull.
2. Read CLAUDE.md, docs/CLIX_TEAM_CONTEXT.md and team/README.md in that repo. Tell me in 3 short
   lines how the team channel works (inbox, reports, results).
3. Read my inbox, team/inbox/[omar / seif].md, and tell me the tasks. My old kit folder (the zip kit
   I used before) is D:\clix_kit — check that it exists, or ask me where it is.
4. Do the tasks in order with me, following data_kit/CLAUDE.md. Ask me before moving files,
   installing anything, or pushing.
5. Before you stop, tell me exactly how to start the next session.
```

## Every later session

```powershell
cd D:\clix_data\data_kit
claude
```
Then say: **"Check my inbox."** Claude pulls the repo, reads your inbox and continues.
