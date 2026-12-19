# Finish the full run on its own (survives the Claude session dropping):
# Waie matching (resumes from its checkpoint), engagement, spot checks, summary, then the CLIX box.
$ErrorActionPreference = "Continue"
Set-Location "D:\Claude Projects\CLIX Code\data_collection"
$env:PYTHONIOENCODING = "utf-8"
python run_test.py cache/full_eps/waie cache/full_clips_waie,cache/full_clips_waie_yt results_waie.json *>> cache/match_waie2.log
python engagement.py results_waie.json *>> cache/finish.log
python spotcheck.py results_kamel.json cache/full_eps/kamel *>> cache/spot_kamel.log
python spotcheck.py results_waie.json cache/full_eps/waie *>> cache/spot_waie.log
python summarize.py results_kamel.json results_waie.json *>> cache/finish.log
"done" | Out-File cache/finish_done.txt
Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','"D:\Claude Projects\CLIX Code\data_collection\notify_box.ps1"','-Text','"CLIX full run: matching finished. Claude is writing the report."'
