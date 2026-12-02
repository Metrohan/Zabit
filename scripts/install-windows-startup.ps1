$ErrorActionPreference = "Stop"

$RepoDir = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $RepoDir ".venv\Scripts\pythonw.exe"

if (-not (Test-Path $PythonW)) {
    Write-Error "Bulunamadı: $PythonW. Önce .venv kurup 'pip install -e `".[cuda,windows,tray,calendar]`"' (veya cpu) çalıştır."
    exit 1
}

$StartupDir = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupDir "zabit.lnk"

$WScriptShell = New-Object -ComObject WScript.Shell
$Shortcut = $WScriptShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "-m zabit daemon"
$Shortcut.WorkingDirectory = $RepoDir
$Shortcut.Description = "zabit (Google Calendar + Whisper + Markdown Vault)"
$Shortcut.Save()

Write-Host "Windows Başlangıç kısayolu oluşturuldu: $ShortcutPath"
Write-Host "Şimdi başlatmak için: Start-Process `"$PythonW`" -ArgumentList `"-m zabit daemon`""
