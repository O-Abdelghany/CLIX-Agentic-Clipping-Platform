# Re-match Waie after SEtCAk3dd5E was re-downloaded in full (old file had a 320 s hole).
# Old results are in backup_2026-12-18_waie_before_rematch/. Runs detached; writes cache/rematch_waie_done.txt at the end.
$ErrorActionPreference = "Continue"
Set-Location "D:\Claude Projects\CLIX Code\data_collection"
$env:PYTHONIOENCODING = "utf-8"
python run_test.py cache/full_eps/waie cache/full_clips_waie,cache/full_clips_waie_yt results_waie.json *>> cache/rematch_waie.log
python engagement.py results_waie.json *>> cache/rematch_waie.log
python spotcheck.py results_waie.json cache/full_eps/waie *>> cache/rematch_waie.log
python summarize.py results_kamel.json results_waie.json *>> cache/rematch_waie.log
"done" | Out-File cache/rematch_waie_done.txt
