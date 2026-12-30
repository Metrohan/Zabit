# Zabit kabuk katmani (PowerShell).
#
# Bu dosya depoda durur ve HICBIR kisisel deger icermez: butun yollar ve adlar
# depo kokundeki .env dosyasindan okunur (.env .gitignore icinde, yani hic
# commit edilmez). Kurulum ve guncelleme: scripts/install-windows-shell.ps1
#
# Kullanim (alias adi .env icindeki ZABIT_ALIAS ile belirlenir, varsayilan zb):
#   zb                 -> kaydi baslat / durdur (durdurunca ozet zinciri kosar)
#   zb "Baslik"        -> baslikla baslat
#   zb durum           -> ne yaptigini soyle (durum, asama, kanal seviyeleri)
#   zb son             -> en son uretilen toplanti notunu ac
#   zb panel           -> yerel kontrol panelini ac
#   zb kapat           -> arka plandaki daemon'u durdur
#   zb yardim          -> bu liste

$script:ZabitHome = Split-Path -Parent $PSScriptRoot

function Read-ZabitEnv {
    <#  .env dosyasini okur: ANAHTAR=deger satirlari, # ile baslayanlar yorum.  #>
    $degerler = @{}
    $envPath = Join-Path $script:ZabitHome '.env'
    if (Test-Path $envPath) {
        foreach ($satir in Get-Content $envPath -Encoding UTF8) {
            $t = $satir.Trim()
            if ($t -eq '' -or $t.StartsWith('#')) { continue }
            $i = $t.IndexOf('=')
            if ($i -lt 1) { continue }
            $ad = $t.Substring(0, $i).Trim()
            $deger = $t.Substring($i + 1).Trim().Trim('"')
            $degerler[$ad] = $deger
        }
    }
    return $degerler
}

function Get-ZabitAyar {
    $e = Read-ZabitEnv
    $home_ = if ($e['ZABIT_HOME']) { $e['ZABIT_HOME'] } else { $script:ZabitHome }
    $exe = if ($e['ZABIT_EXE']) { $e['ZABIT_EXE'] } else { Join-Path $home_ '.venv\Scripts\zabit.exe' }
    $pythonw = if ($e['ZABIT_PYTHONW']) { $e['ZABIT_PYTHONW'] } else { Join-Path $home_ '.venv\Scripts\pythonw.exe' }
    $config = $e['ZABIT_CONFIG']
    if (-not $config) { $config = Join-Path $env:APPDATA 'zabit\config.toml' }
    $port = if ($e['ZABIT_PORT']) { [int]$e['ZABIT_PORT'] } else { 8765 }
    $otoDaemon = if ($e.ContainsKey('ZABIT_AUTO_DAEMON')) { $e['ZABIT_AUTO_DAEMON'] -ne '0' } else { $true }
    [pscustomobject]@{
        Home       = $home_
        Exe        = $exe
        PythonW    = $pythonw
        Config     = $config
        ConfigDir  = Split-Path -Parent $config
        Port       = $port
        OtoDaemon  = $otoDaemon
        Tepsi      = if ($e.ContainsKey('ZABIT_TRAY')) { $e['ZABIT_TRAY'] -ne '0' } else { $false }
        Kayitlar   = Get-ZabitKayitDizini -Env $e -Config $config
        Alias      = if ($e['ZABIT_ALIAS']) { $e['ZABIT_ALIAS'] } else { 'zb' }
    }
}

function Get-ZabitKayitDizini {
    <#  Kayitlarin yeri Python tarafinda config.toml'daki `general.data_dir`
        ile belirleniyor. Kabuk ayri bir varsayilan tutarsa ikisi sessizce
        ayrisir: `zb kurtar` bos klasore bakip "islenmemis kayit yok" der,
        oysa kayitlar oteki klasorde durur. O yuzden burada da ayni dosya
        okunuyor; .env'deki ZABIT_RECORDINGS yine her ikisini de ezer.  #>
    param([hashtable]$Env, [string]$Config)
    if ($Env['ZABIT_RECORDINGS']) { return $Env['ZABIT_RECORDINGS'] }
    if ($Config -and (Test-Path $Config)) {
        $satir = Select-String -Path $Config -Pattern '^\s*data_dir\s*=\s*"([^"]+)"' -ErrorAction SilentlyContinue |
                 Select-Object -First 1
        if ($satir) {
            $veri = $satir.Matches[0].Groups[1].Value
            if ($veri.Trim()) { return (Join-Path $veri 'recordings') }
        }
    }
    return (Join-Path $env:LOCALAPPDATA 'zabit\recordings')
}

function Repair-ZabitRuntime {
    <#  Panel cevap veriyor ama runtime.json yok: token panelin kendi HTML'inde
        gomulu oldugu icin dosya oradan yeniden kurulabilir.  #>
    param($Ayar, [string]$Url)
    try {
        $html = (Invoke-WebRequest -Uri "$Url/" -TimeoutSec 8 -UseBasicParsing).Content
        if ($html -notmatch '(?:const CSRF_TOKEN = |csrf: )"([^"]+)"') { return $false }
        $token = $Matches[1]
        $surecId = (Get-NetTCPConnection -LocalPort $Ayar.Port -State Listen -ErrorAction SilentlyContinue |
                    Select-Object -First 1).OwningProcess
        $govde = @{ url = $Url; csrf = $token; pid = $surecId } | ConvertTo-Json -Compress
        Set-Content -Path (Join-Path $Ayar.ConfigDir 'runtime.json') -Value $govde -Encoding utf8 -NoNewline
        Write-Host "zabit: runtime.json eksikti, panelden yeniden kuruldu." -ForegroundColor DarkGray
        return $true
    } catch { return $false }
}

function Get-ZabitDurum {
    <#  Calisan daemon/ui varsa /api/status govdesini doner, yoksa $null.

        runtime.json tek dogruluk kaynagi DEGIL: dosya yoksa bile porta
        soruluyor. Sebebi olculdu (28 Aralik): bir pytest kosumu gercek
        yapilandirma dizinindeki runtime.json'u silmisti ve o sirada CANLI bir
        toplanti kaydediliyordu. Daemon sapsaglamdi, panel 200 donuyordu, ama
        kabuk "daemon yok" dedi; 'zb' kaydi durduramadi, cunku CSRF o dosyayla
        birlikte gitmisti.  #>
    param($Ayar)
    $rt = Join-Path $Ayar.ConfigDir 'runtime.json'
    $url = $null
    if (Test-Path $rt) {
        try { $url = ((Get-Content $rt -Raw -Encoding UTF8 | ConvertFrom-Json).url).TrimEnd('/') } catch { $url = $null }
    }
    if (-not $url) { $url = "http://127.0.0.1:$($Ayar.Port)" }
    try {
        $durum = Invoke-RestMethod -Uri "$url/api/status" -TimeoutSec 3
    } catch {
        # Daemon olmus ama dosya kalmis: bayat runtime.json sonraki toggle'a
        # "Gecersiz CSRF token" dedirtir, o yuzden burada siliniyor.
        if (Test-Path $rt) { Remove-Item $rt -Force -ErrorAction SilentlyContinue }
        return $null
    }
    if (-not (Test-Path $rt)) { $null = Repair-ZabitRuntime -Ayar $Ayar -Url $url }
    return $durum
}

function Start-ZabitDaemon {
    <#  Daemon'u pencere acmadan baslatir ve panel cevap verene kadar bekler.  #>
    param($Ayar)
    if (-not (Test-Path $Ayar.PythonW)) {
        throw "Bulunamadi: $($Ayar.PythonW). Once .venv kurulmali."
    }
    # Tek ornek korumasi: Windows ayni portu iki surece birden dinletebiliyor ve
    # istekler rastgele birine gidiyor, yani ikinci daemon sessizce zombi uretir.
    $dinleyen = Get-NetTCPConnection -LocalPort $Ayar.Port -State Listen -ErrorAction SilentlyContinue
    if ($dinleyen) {
        throw "$($Ayar.Port) portunu zaten bir sure dinliyor ama panel cevap vermiyor. '$($Ayar.Alias) kapat' ile temizleyip tekrar dene."
    }
    $argv = @('-m', 'zabit')
    if (Test-Path $Ayar.Config) { $argv += @('--config', $Ayar.Config) }
    $argv += @('daemon', '--port', "$($Ayar.Port)")
    # Tepsi varsayilan olarak kapali. Bir zamanlar zorunluydu: tepsi acikken
    # kayit baslatmak daemon'u bloklar, panel cevap vermezdi (kusur 11, toggle
    # 5,8 sn sonra ReadTimeout). O kusur 28 Aralik'ta kokunden cozuldu
    # (bildirim artik kendi is parcaciginda kosuyor) ve tepsili daemonla tam
    # zincir olculdu; simdi kapali olmasi yalnizca bir TERCIH: gorunur bir
    # simge istemeyen kurulum. Istenirse .env icinde ZABIT_TRAY=1 yapilir.
    if (-not $Ayar.Tepsi) { $argv += '--no-tray' }
    Start-Process -FilePath $Ayar.PythonW -ArgumentList $argv -WorkingDirectory $Ayar.Home -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 400
        if (Get-ZabitDurum -Ayar $Ayar) { return $true }
    }
    return $false
}

# Kaydin ust sinirini bir zamanlar burada, ayri bir bekci sureciyle uygulardik.
# Artik daemon kendisi uyguluyor (config.toml: max_recording_minutes,
# remind_every_minutes): o kol cagri kayitlarini da kapsiyor, kabuk ise yalniz
# kendi baslattigi kaydi gorebiliyordu, ve bir surec eksik.

function Test-ZabitTranskript {
    <#  Bu kaydin transkripti var mi? Iki yere de bakilir: 28 Aralik'tan once
        transkript sesin yaninda `<ad>.wav.transcript.txt` olarak dururdu,
        simdi `<veri>/transcripts/<ad>.txt` altinda. Eski yerdeki dosya hala
        gecerlidir, yoksa tasima bir saatlik kaydi yeniden yazdirtir.

        Ayni mantik Python tarafinda `zabit.datastore.transcript_path` icinde
        duruyor; ikisi ayrisirsa `zb durum` ile daemon'un oksuz sayisi
        catisir, o yuzden ikisi birlikte degistirilir.  #>
    param($Ayar, $Ses)
    if (Test-Path ($Ses.FullName + '.transcript.txt')) { return $true }
    $yeni = Join-Path (Split-Path -Parent $Ayar.Kayitlar) ('transcripts\' + [IO.Path]::GetFileNameWithoutExtension($Ses.Name) + '.txt')
    return (Test-Path $yeni)
}

function Get-ZabitOksuz {
    <#  Islenmemis kayitlar: yaninda .transcript.txt olmayan .wav dosyalari.
        Daemon olurse ya da makine yeniden baslarsa kayit dosyasi kalir ama ozet
        hic kosmaz ve bunu soyleyen kimse yoktur.

        O ANDA KAYDEDILEN dosya oksuz degildir: 28 Aralik'ta 'zb durum', daemon'un
        o anda kaydettigi toplanti icin "1 islenmemis kayit" dedi. Tazelik ayirt
        etmiyor, cunku NTFS degisiklik damgasini tembel yaziyor: canli dosyanin
        damgasi on bir dakika geride kaldigi halde dosya her saniye buyuyordu.
        Hangi dosyanin canli oldugunu daemon biliyor, $Aktif ondan gelir.  #>
    param($Ayar, [string[]]$Aktif)
    if (-not (Test-Path $Ayar.Kayitlar)) { return @() }
    Get-ChildItem -Path $Ayar.Kayitlar -Filter '*.wav' -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notmatch '\.cikis[0-9]+\.wav$' -and $_.Length -gt 1024 } |
        Where-Object { $_.FullName -notin $Aktif } |
        Where-Object { -not (Test-ZabitTranskript -Ayar $Ayar -Ses $_) } |
        Sort-Object LastWriteTime
}

function Invoke-ZabitCli {
    param($Ayar, [string[]]$ZabitArgs)
    $argv = @()
    if (Test-Path $Ayar.Config) { $argv += @('--config', $Ayar.Config) }
    $argv += $ZabitArgs
    & $Ayar.Exe @argv
}

function Write-ZabitOksuzUyarisi {
    param($Ayar, [string[]]$Aktif)
    $oksuz = @(Get-ZabitOksuz -Ayar $Ayar -Aktif $Aktif)
    if ($oksuz.Count -eq 0) { return }
    $en = $oksuz[0]
    Write-Host ("zabit: " + $oksuz.Count + " islenmemis kayit var (en eskisi " + $en.LastWriteTime.ToString('d MMM HH:mm') + ", " + [int]($en.Length/1MB) + " MB). '" + $Ayar.Alias + " kurtar' ile isle.") -ForegroundColor Yellow
}

function Invoke-Zabit {
    [CmdletBinding()]
    param(
        [Parameter(Position = 0)][string]$Komut,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Kalan
    )

    $ayar = Get-ZabitAyar
    if (-not (Test-Path $ayar.Exe)) {
        Write-Error "Zabit bulunamadi: $($ayar.Exe). .env icindeki ZABIT_EXE yolunu guncelle veya scripts/install-windows-shell.ps1 calistir."
        return
    }

    switch -Regex ($Komut) {
        '^(durum|status)$' {
            $d = Get-ZabitDurum -Ayar $ayar
            if (-not $d) {
                Write-Host "zabit: calisan daemon yok (kayit da yok)."
                Write-ZabitOksuzUyarisi -Ayar $ayar
                return
            }
            Write-Host ("durum   : " + $d.state)
            if ($d.processing_stage) { Write-Host ("isleniyor: " + $d.processing_count + " kayit, asama " + $d.processing_stage) }
            if ($d.channel_levels)   { Write-Host ("seviye  : " + $d.channel_levels) }
            if ($d.last_error)       { Write-Host ("hata    : " + $d.last_error) -ForegroundColor Yellow }
            if ($d.last_report)      { Write-Host ("son not : " + $d.last_report.note_path) }
            Write-ZabitOksuzUyarisi -Ayar $ayar -Aktif $d.busy_recordings
            return
        }
        '^(son|note)$' {
            $d = Get-ZabitDurum -Ayar $ayar
            $yol = if ($d -and $d.last_report) { $d.last_report.note_path } else { $null }
            if (-not $yol) { Write-Host "zabit: bu oturumda yazilmis not yok."; return }
            # Hangi dosyanin acildigi soylenir: sessizce acilan bir pencere,
            # acilmamis bir pencereden ayirt edilemiyordu.
            Write-Host "zabit: aciliyor -> $yol"
            Invoke-Item -LiteralPath $yol
            return
        }
        '^(kurtar|recover)$' {
            # Daemon kaydederken o dosyayi islemeye kalkmak kaydi bozardi.
            $aktif = (Get-ZabitDurum -Ayar $ayar).busy_recordings
            $oksuz = @(Get-ZabitOksuz -Ayar $ayar -Aktif $aktif)
            if ($oksuz.Count -eq 0) { Write-Host "zabit: islenmemis kayit yok."; return }
            $hedef = $oksuz[0]
            Write-Host ("zabit: isleniyor -> " + $hedef.Name + " (" + [int]($hedef.Length/1MB) + " MB, " + $hedef.LastWriteTime.ToString('yyyy-MM-dd HH:mm') + ")")
            if ($oksuz.Count -gt 1) { Write-Host ("       sirada " + ($oksuz.Count - 1) + " kayit daha var.") -ForegroundColor DarkGray }
            Invoke-ZabitCli -Ayar $ayar -ZabitArgs @('process', $hedef.FullName)
            return
        }
        '^(panel|ui)$' {
            # Daemon zaten panelini kendi aciyor: ikinci bir sunucu kaldirmak
            # yerine calisanin URL'ini aciyoruz. Olculdu (28 Aralik): daemon
            # koscarken 'zb panel' portu alamayip yigin izi basiyordu. Once
            # sessizce "calisiyor" gorunuyordu, cunku o sessizlik kusur 12'nin
            # kendisiydi: iki sunucu ayni portu paylasiyordu.
            #
            # Panel artik tarayicida degil, Zabit'in kendi penceresinde acilir
            # (29 Aralik). 'zabit ui' calisan bir Zabit bulursa onun penceresi
            # olur ya da acik pencereyi one getirir; bulamazsa kendisi baslar ve
            # pencere kapaninca biter. pythonw ile ayrik baslatiliyor: konsoldan
            # baslatilsa pencere acik kaldikca kabuk kilitli kalirdi.
            $d = Get-ZabitDurum -Ayar $ayar
            $argv = @('-m', 'zabit')
            if (Test-Path $ayar.Config) { $argv += @('--config', "`"$($ayar.Config)`"") }
            $argv += @('ui', '--port', "$($ayar.Port)")
            Write-Host ("zabit: " + $(if ($d) { 'calisan panelin penceresi aciliyor' } else { 'panel aciliyor' }))
            Start-Process -FilePath $ayar.PythonW -ArgumentList $argv -WorkingDirectory $ayar.Home | Out-Null
            return
        }
        '^(kapat|stop-daemon)$' {
            # Daemon'un kendi PID'i runtime.json'da yaziyor; o okunamazsa sureci
            # panelin dinledigi porttan buluyoruz. Iki yolda da yalnizca
            # python/zabit adli bir sure durduruluyor.
            $d = Get-ZabitDurum -Ayar $ayar
            if (-not $d) { Write-Host "zabit: calisan daemon yok."; return }
            # Toplanti icinde 'kapat' demek tek adim olmali: kayit bitirilir,
            # ozet BEKLENIR, sonra daemon durur. Yarida kesmek 47 dakikalik bir
            # kaydin notunu hic yazdirmazdi; iki adim istemek de kullaniciyi
            # "once zb, sonra zb kapat" diye beklemeye zorluyordu.
            if ($d.state -eq 'recording') {
                Write-Host "zabit: kayit suruyor, once bitiriliyor (not yazilacak)..." -ForegroundColor Cyan
                Invoke-ZabitCli -Ayar $ayar -ZabitArgs @('toggle') | Out-Null
                Start-Sleep -Seconds 1
                $d = Get-ZabitDurum -Ayar $ayar
            }
            if ($d -and $d.state -eq 'processing') {
                Write-Host "zabit: ozet kosuyor, bitmesi bekleniyor (Ctrl+C ile cikabilirsin, is arkada surer)." -ForegroundColor Cyan
                $sonAsama = ''
                $basla = Get-Date
                while ($d -and $d.state -eq 'processing') {
                    if ($d.processing_stage -and $d.processing_stage -ne $sonAsama) {
                        $sonAsama = $d.processing_stage
                        Write-Host ("  asama: " + $sonAsama + "  (" + [int]((Get-Date) - $basla).TotalSeconds + " sn)") -ForegroundColor DarkGray
                    }
                    if (((Get-Date) - $basla).TotalMinutes -gt 60) {
                        Write-Host "zabit: ozet bir saattir surdu, beklemeyi birakiyorum. Daemon'a dokunulmadi." -ForegroundColor Yellow
                        return
                    }
                    Start-Sleep -Seconds 5
                    $d = Get-ZabitDurum -Ayar $ayar
                }
                if (-not $d) { Write-Host "zabit: daemon kendiliginden kapanmis."; return }
                if ($d.last_error) { Write-Host ("zabit: ozet hatayla bitti -> " + $d.last_error) -ForegroundColor Yellow }
                elseif ($d.last_report) { Write-Host ("zabit: not yazildi -> " + $d.last_report.note_path) -ForegroundColor Green }
            }
            if ($d -and $d.state -eq 'recording') {
                Write-Host "zabit: kayit hala suruyor, daemon'a dokunulmadi. '$($ayar.Alias)' ile bitir." -ForegroundColor Yellow
                return
            }
            $surec = $null
            try {
                $rtPid = (Get-Content (Join-Path $ayar.ConfigDir 'runtime.json') -Raw -Encoding UTF8 | ConvertFrom-Json).pid
                if ($rtPid) { $surec = Get-Process -Id $rtPid -ErrorAction SilentlyContinue }
            } catch { $surec = $null }
            if (-not $surec) {
                $baglanti = Get-NetTCPConnection -LocalPort $ayar.Port -State Listen -ErrorAction SilentlyContinue |
                            Select-Object -First 1
                if (-not $baglanti) { Write-Host "zabit: $($ayar.Port) portunu dinleyen sure bulunamadi."; return }
                $surec = Get-Process -Id $baglanti.OwningProcess -ErrorAction SilentlyContinue
            }
            if (-not $surec) { Write-Host "zabit: sure okunamadi."; return }
            if ($surec.ProcessName -notmatch '^(python|pythonw|zabit)$') {
                Write-Host "zabit: $($ayar.Port) portunu baska bir program tutuyor ($($surec.ProcessName)), dokunulmadi." -ForegroundColor Yellow
                return
            }
            Stop-Process -Id $surec.Id -ErrorAction SilentlyContinue
            Write-Host "zabit: daemon durduruldu ($($surec.ProcessName), PID $($surec.Id))."
            return
        }
        '^(yardim|help|-h|--help)$' {
            $a = $ayar.Alias
            Write-Host "$a            kaydi baslat / durdur"
            Write-Host "$a `"Baslik`"   baslikla baslat"
            Write-Host "$a durum      durum, asama, kanal seviyeleri"
            Write-Host "$a son        en son toplanti notunu ac"
            Write-Host "$a panel      yerel kontrol paneli"
            Write-Host "$a kurtar     islenmemis bir kaydi isle (daemon olduyse kalan kayit)"
            Write-Host "$a kapat      arka plandaki daemon'u durdur"
            Write-Host ""
            Write-Host "Kayit ust siniri daemon tarafinda: config.toml -> [recorder] max_recording_minutes (dolunca durur ve ozetlenir)" -ForegroundColor DarkGray
            return
        }
    }

    # Komut verilmediyse ya da tirnakli bir baslik verildiyse: kaydi baslat/durdur.
    $baslik = @()
    if ($Komut) { $baslik += $Komut }
    if ($Kalan) { $baslik += $Kalan }
    $baslikMetni = ($baslik -join ' ').Trim()

    $durum = Get-ZabitDurum -Ayar $ayar
    if (-not $durum) {
        if (-not $ayar.OtoDaemon) {
            Write-Error "Calisan zabit daemon yok. Once 'zabit daemon' baslat ya da .env icinde ZABIT_AUTO_DAEMON=1 yap."
            return
        }
        Write-Host "zabit: daemon ayaga kaldiriliyor..." -ForegroundColor DarkGray
        if (-not (Start-ZabitDaemon -Ayar $ayar)) {
            Write-Error "Daemon 16 saniyede cevap vermedi. 'zabit daemon' komutunu elle calistirip hatayi oku."
            return
        }
        $durum = Get-ZabitDurum -Ayar $ayar
    }

    if ($durum.state -eq 'processing') {
        Write-Host "zabit: onceki kayit arkada isleniyor (asama: $($durum.processing_stage)), yeni kayit basliyor." -ForegroundColor DarkGray
    }

    $argv = @('toggle')
    if ($baslikMetni) { $argv += @('--title', $baslikMetni) }
    $oncekiDurum = $durum.state
    $cikti = Invoke-ZabitCli -Ayar $ayar -ZabitArgs $argv 2>&1
    $hataliMi = $LASTEXITCODE -ne 0

    if (-not $hataliMi) {
        $cikti | Where-Object { $_ -is [string] -and $_ } | ForEach-Object { Write-Host $_ }
        if (($cikti -join ' ') -match 'started') {
            Write-ZabitOksuzUyarisi -Ayar $ayar -Aktif (Get-ZabitDurum -Ayar $ayar).busy_recordings
        }
        return
    }

    # toggle'in kendi zaman asimi 5 saniye; kayit yine de baslamis olabilir, o
    # yuzden hata metnini basmadan once durumu okuyup gercegi soyluyoruz.
    Start-Sleep -Seconds 2
    $sonra = Get-ZabitDurum -Ayar $ayar
    if ($sonra -and $sonra.state -ne $oncekiDurum) {
        Write-Host "zabit: komut zaman asimina ugradi ama durum degisti: $($sonra.state)" -ForegroundColor Yellow
        return
    }
    Write-Host "zabit: toggle basarisiz ve durum degismedi ($oncekiDurum)." -ForegroundColor Red
    Write-Host "       Ayrinti icin: `"$($ayar.Exe)`" --config `"$($ayar.Config)`" toggle" -ForegroundColor DarkGray
}

# Alias adi .env dosyasindan gelir, yani adi degistirmek icin bu dosya degil .env duzenlenir.
$script:ZabitAlias = (Get-ZabitAyar).Alias
if ($script:ZabitAlias) {
    Set-Alias -Name $script:ZabitAlias -Value Invoke-Zabit -Scope Global -Force
}
