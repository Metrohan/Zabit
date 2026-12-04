$ErrorActionPreference = "Stop"

$RepoDir = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $RepoDir ".venv\Scripts\pythonw.exe"

if (-not (Test-Path $PythonW)) {
    Write-Error "Not found: $PythonW. Create .venv and install zabit first."
    exit 1
}

$StartMenuDir = Join-Path ([Environment]::GetFolderPath("Programs")) "Zabit"
New-Item -ItemType Directory -Force -Path $StartMenuDir | Out-Null

$WScriptShell = New-Object -ComObject WScript.Shell

# App launcher shortcut (opens native --app window)
$AppShortcut = $WScriptShell.CreateShortcut((Join-Path $StartMenuDir "Zabit.lnk"))
$AppShortcut.TargetPath = $PythonW
$AppShortcut.Arguments = "-m zabit ui"
$AppShortcut.WorkingDirectory = $RepoDir
$AppShortcut.Description = "Zabıt — Local-First AI Meeting Recorder & Summarizer"
$AppShortcut.Save()

# Global hotkey shortcut (Ctrl+Alt+Z toggles recording)
$ToggleShortcut = $WScriptShell.CreateShortcut((Join-Path $StartMenuDir "Zabit Toggle Recording.lnk"))
$ToggleShortcut.TargetPath = $PythonW
$ToggleShortcut.Arguments = "-m zabit toggle"
$ToggleShortcut.WorkingDirectory = $RepoDir
$ToggleShortcut.Hotkey = "CTRL+ALT+Z"
$ToggleShortcut.Description = "Toggle Zabıt meeting recording (Ctrl+Alt+Z)"
$ToggleShortcut.Save()

Write-Host "Start Menu shortcuts created in: $StartMenuDir"
Write-Host "Global hotkey Ctrl+Alt+Z bound to: zabit toggle"
