# Moving to the new kit (for Omar and Seif)

You ran the old zip kit. The kit now lives in the team repo (folder `data_kit`) and updates itself. Your data is moved over, and only the two changed steps are re-run. Nothing is downloaded or matched again.

## 1. Get the kit (PowerShell, once)

```powershell
git clone https://github.com/O-Abdelghany/CLIX-Agentic-Clipping-Platform.git D:\clix_data
cd D:\clix_data\data_kit
claude
```

Use a drive with free space. If you don't have git: `winget install Git.Git`, then open a new PowerShell.

## 2. Paste this into Claude

Put your old kit folder in the first line:

```
My old kit folder is [e.g. D:\clix_kit]. Read CLAUDE.md, then:
1. Move my my_config.json, cookies, cache, output and manual_urls_*.txt from the old folder into this data_kit folder (ask me first; move, don't copy).
2. Make the .venv and install requirements (README Part 1, step 3).
3. Run check, then upgrade, and tell me what it re-ran.
4. Show me the new spotcheck.md for each podcast. My old yes/no answers should still be there; tell me if any row is empty.
5. Tell me which share files to send to ammar.
```

## 3. Send the new files

Send ammar the new files from `output\share\`. They now include the engagement numbers.

## Every later session

```powershell
cd D:\clix_data\data_kit
claude
```

Then paste: `Read CLAUDE.md. Update the kit and run upgrade, tell me what changed, then continue where we stopped.`
