param([string]$Text = "CLIX proof test finished")
# Fallback notification: a message box that stays on top of all windows.
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false}
[System.Windows.Forms.MessageBox]::Show($owner, $Text, "CLIX") | Out-Null
