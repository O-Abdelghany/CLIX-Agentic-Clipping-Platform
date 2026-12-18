# Start prompts (copy into Claude Code)

## First time

0. **Install Claude Code** (once): in PowerShell run `irm https://claude.ai/install.ps1 | iex`, **close and reopen PowerShell**, and check that `claude --version` prints a version. Details in README.md, "A. Install Claude Code". You need a paid Claude plan.
1. Get the kit (a separate copy of the team repo, just for data work):
   ```powershell
   git clone https://github.com/O-Abdelghany/CLIX-Agentic-Clipping-Platform.git D:\clix_data
   cd D:\clix_data\data_kit
   claude
   ```
2. Fill in the [brackets] below and paste the whole prompt.

```
Hi! I'm [YOUR NAME] from the CLIX team. Read CLAUDE.md in this folder first, then README.md, CHANGELOG.md, CHECKLIST.md and FORMAT.md.

Help me run the CLIX clip collection kit on my PC, exactly as CLAUDE.md says.

My name for the config ("person"): [your name in small English letters, e.g. omar]
My podcasts (one at a time, in this order):
1. [podcast name] — YouTube channel: [link, or "please find it"]
2. [podcast name] — YouTube channel: [link, or "please find it"]

Clip accounts I already know (fan pages are REQUIRED: we'll find at least 3 fan/clipper accounts per podcast together in step 3b):
- [e.g. https://www.tiktok.com/@some_clipper — fan]

Do I want Instagram links? [yes / no]

[If you ran the old zip kit before:] My old kit folder is [e.g. D:\clix_kit]. Move my data from it into this folder (ask me first), then run upgrade.

Remember: fan/clipper pages are a core source. In step 3b, help me find at least 3 fan accounts per podcast (TikTok first, then Instagram) and search each guest in my browser.

Start by checking my PC setup (README Part 1) and tell me what's missing. Ask me before installing anything.
Then build my_config.json with me (or reuse my existing one), and run the steps one podcast at a time.
Stop and ask me whenever CLAUDE.md says to, especially for the guest-name list and the spot-check.
Explain each step to me in simple English.
```

## Every later session

```
cd D:\clix_data\data_kit
claude
```
Then paste:
```
Read CLAUDE.md. Update the kit and run upgrade as it says, tell me what changed, then continue where we stopped.
```
