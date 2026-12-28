# Zabit kabuk katmanini kurar ve gunceller (Windows / PowerShell 7+).
#
# Ne yapar:
#   1. Depo kokundeki .env dosyasina ZABIT_* degiskenlerini yazar (varsa gunceller,
#      diger satirlara dokunmaz). .env .gitignore icinde oldugu icin kisisel
#      yollar hicbir zaman commit edilmez.
#   2. ZABIT_HOME kullanici ortam degiskenini kurar, boylece PowerShell profilinde
#      de sabit bir yol durmaz.
#   3. PowerShell profiline isaretli bir blok ekler; blok zaten varsa yerinde
#      guncellenir, ikinci kez eklenmez.
#
# Kullanim:
#   pwsh -File scripts\install-windows-shell.ps1
#   pwsh -File scripts\install-windows-shell.ps1 -Alias kayit -Port 8765
#   pwsh -File scripts\install-windows-shell.ps1 -NoProfile    # yalnizca .env ve ZABIT_HOME

[CmdletBinding()]
param(
    [string]$Alias = 'zb',
    [int]$Port = 8765,
    [string]$Config = '',
    [switch]$NoProfile
)

$ErrorActionPreference = 'Stop'

$RepoDir = Split-Path -Parent $PSScriptRoot
$EnvPath = Join-Path $RepoDir '.env'
$ShellPath = Join-Path $RepoDir 'scripts\zabit-shell.ps1'

if (-not (Test-Path $ShellPath)) {
    Write-Error "Bulunamadi: $ShellPath"
    exit 1
}
if (-not $Config) {
    $Config = Join-Path $env:APPDATA 'zabit\config.toml'
}

$Exe = Join-Path $RepoDir '.venv\Scripts\zabit.exe'
$PythonW = Join-Path $RepoDir '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $Exe)) {
    Write-Warning "Henuz kurulmamis gorunuyor: $Exe (once .venv kurup 'pip install -e .' calistir). .env yine de yazilacak."
}

# 1) .env: ZABIT_* satirlarini yaz ya da guncelle, geri kalanina dokunma.
$yeniDegerler = [ordered]@{
    ZABIT_HOME        = $RepoDir
    ZABIT_EXE         = $Exe
    ZABIT_PYTHONW     = $PythonW
    ZABIT_CONFIG      = $Config
    ZABIT_PORT        = "$Port"
    ZABIT_ALIAS       = $Alias
    ZABIT_AUTO_DAEMON = '1'
    ZABIT_TRAY        = '0'
    # ZABIT_RECORDINGS yazilmiyor: kayitlarin yeri config.toml'daki
    # general.data_dir ile belirleniyor ve iki kaynak tutmak ikisini sessizce
    # ayristirir (olculdu 28 Ara: .env eski yolu sabitleyince `zb kurtar` bos
    # klasore bakti). Baska bir yer gerekiyorsa anahtar elle eklenebilir.
}

$satirlar = if (Test-Path $EnvPath) { @(Get-Content $EnvPath -Encoding UTF8) } else { @() }
$cikti = New-Object System.Collections.Generic.List[string]
$yazilan = @{}

foreach ($satir in $satirlar) {
    $t = $satir.Trim()
    $eslesti = $false
    if ($t -ne '' -and -not $t.StartsWith('#') -and $t.Contains('=')) {
        $ad = $t.Substring(0, $t.IndexOf('=')).Trim()
        if ($yeniDegerler.Contains($ad)) {
            $cikti.Add("$ad=$($yeniDegerler[$ad])")
            $yazilan[$ad] = $true
            $eslesti = $true
        }
    }
    if (-not $eslesti) { $cikti.Add($satir) }
}

$eklenecek = @($yeniDegerler.Keys | Where-Object { -not $yazilan.ContainsKey($_) })
if ($eklenecek.Count -gt 0) {
    if ($cikti.Count -gt 0 -and $cikti[$cikti.Count - 1].Trim() -ne '') { $cikti.Add('') }
    # Baslik yorumu yalnizca dosyada yoksa yazilir, yoksa her ek anahtarda tekrarlanir.
    $basliklar = @(
        '# Zabit kabuk katmani (scripts/install-windows-shell.ps1 tarafindan yazildi).',
        '# Alias adini degistirmek icin ZABIT_ALIAS satirini duzenle, yeni kabukta gecerli olur.',
        '# ZABIT_TRAY=1 tepsi simgesini acar. Tepsi acikken kayit baslatmak daemon''u',
        '# bloklardi; sebebi 28 Aralik''ta bulunup duzeltildi (durum bildirimi artik kilidin',
        '# disinda kosuyor), yine de varsayilan 0: tepsiye ihtiyacin yoksa bir parca eksik.',
        '# Kaydin ust siniri burada degil, config.toml -> [recorder] max_recording_minutes''te:',
        '# o kol daemon''un icinde ve cagri kayitlarini da kapsiyor.'
    )
    foreach ($b in $basliklar) {
        if (-not ($cikti -contains $b)) { $cikti.Add($b) }
    }
    foreach ($ad in $eklenecek) { $cikti.Add("$ad=$($yeniDegerler[$ad])") }
}

Set-Content -Path $EnvPath -Value $cikti -Encoding UTF8
Write-Host ".env yazildi: $EnvPath"

# 2) ZABIT_HOME kullanici ortam degiskeni (profilde sabit yol kalmasin diye).
[Environment]::SetEnvironmentVariable('ZABIT_HOME', $RepoDir, 'User')
$env:ZABIT_HOME = $RepoDir
Write-Host "ZABIT_HOME kuruldu: $RepoDir"

# 3) PowerShell profiline isaretli blok.
if (-not $NoProfile) {
    $ProfilePath = $PROFILE.CurrentUserAllHosts
    $baslangic = '# >>> zabit kabuk katmani >>>'
    $bitis = '# <<< zabit kabuk katmani <<<'
    $blok = @(
        $baslangic,
        '# Bu blok scripts/install-windows-shell.ps1 tarafindan yonetilir, elle duzenleme.',
        '# Yol burada yazmaz: ZABIT_HOME kullanici ortam degiskeninden gelir. Yeni surecler',
        '# degiskeni devralmamis olabilecegi icin bos ise kayit defterinden tazeleniyor.',
        'if (-not $env:ZABIT_HOME) {',
        '    $env:ZABIT_HOME = [Environment]::GetEnvironmentVariable(''ZABIT_HOME'',''User'')',
        '}',
        'if ($env:ZABIT_HOME) {',
        '    $zabitShell = Join-Path $env:ZABIT_HOME "scripts\zabit-shell.ps1"',
        '    if (Test-Path $zabitShell) { . $zabitShell }',
        '}',
        $bitis
    ) -join [Environment]::NewLine

    $dizin = Split-Path -Parent $ProfilePath
    if (-not (Test-Path $dizin)) { New-Item -ItemType Directory -Force -Path $dizin | Out-Null }

    if (Test-Path $ProfilePath) {
        $icerik = Get-Content $ProfilePath -Raw -Encoding UTF8
    } else {
        $icerik = ''
    }

    if ($icerik -match [regex]::Escape($baslangic)) {
        $desen = [regex]::Escape($baslangic) + '[\s\S]*?' + [regex]::Escape($bitis)
        $icerik = [regex]::Replace($icerik, $desen, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $blok })
        Set-Content -Path $ProfilePath -Value $icerik -Encoding UTF8 -NoNewline
        Write-Host "Profildeki blok guncellendi: $ProfilePath"
    } else {
        if ($icerik -and -not $icerik.EndsWith([Environment]::NewLine)) { $icerik += [Environment]::NewLine }
        $icerik += [Environment]::NewLine + $blok + [Environment]::NewLine
        Set-Content -Path $ProfilePath -Value $icerik -Encoding UTF8 -NoNewline
        Write-Host "Profile blok eklendi: $ProfilePath"
    }
}

Write-Host ''
Write-Host "Yeni bir PowerShell acip su komutu dene: $Alias yardim"
Write-Host "Toplantiya girince:  $Alias        (tekrar yazinca durur ve ozet kosar)"
Write-Host "Kayit ust siniri:    config.toml -> [recorder] max_recording_minutes (dolunca durdurup ozetler)"
