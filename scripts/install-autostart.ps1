# Makes the dashboard watcher start by itself when you sign in to Windows (no admin needed), and starts it now.
# It puts one shortcut in your Startup folder. To undo: delete "Autopilot dashboard watcher.lnk" from that folder.
$repo = Split-Path -Parent $PSScriptRoot
$startup = [Environment]::GetFolderPath("Startup")
$link = Join-Path $startup "Autopilot dashboard watcher.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.TargetPath = "$env:WINDIR\System32\conhost.exe"
$s.Arguments = "--headless cmd.exe /c `"$repo\scripts\watch.cmd`""
$s.WorkingDirectory = $repo
$s.WindowStyle = 7
$s.Description = "Connects the Autopilot dashboard to the engine on this PC"
$s.Save()
Write-Output "Shortcut made: $link"
Start-Process -FilePath "$env:WINDIR\System32\conhost.exe" -ArgumentList "--headless cmd.exe /c `"$repo\scripts\watch.cmd`"" -WorkingDirectory $repo -WindowStyle Hidden
Start-Sleep -Seconds 8
$running = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'dashboard watch' }
if ($running) { Write-Output "Watcher running (process $($running.ProcessId -join ', '))" } else { Write-Output "Watcher did not start; see out\dashboard-watch.log" }
