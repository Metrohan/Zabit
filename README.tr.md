# Zabıt (`zabit`) — Türkçe

[English README](README.md)

![Zabıt Gece Paneli — Yerel Kontrol Paneli](docs/dashboard.png)

**Windows ve Linux** uyumlu, yerel öncelikli toplantı ses kaydı, donanıma göre seçilebilir Whisper transkripsiyonu, çoklu LLM özetleme (`Claude CLI` / `Codex CLI` / `Ollama` / `OpenAI-uyumlu API`) ve **Obsidian / Markdown** ikinci beyin entegrasyonu.

## 90 saniyelik toplantıyla dene

[Linux CPU örneğinde](docs/demo/README.md) [örnek sesi](docs/demo/field-notes-meeting.mp3), [gerçek Whisper transkriptini](docs/demo/field-notes-transcript.txt) ve [Obsidian toplantı notunu](docs/demo/2026-12-08-field-notes-preview-check-in.md) görebilirsin. Toplantı kurgu, sesler sentetik.

## Öne Çıkan Özellikler

- **Çift Motorlu & Çift Kanallı Ses Kaydı:**
  - **Native (varsayılan):** Linux PipeWire (`ffmpeg`) ve Windows WASAPI loopback (`pyaudiowpatch`) — mikrofonu **Sol**, sistem sesini **Sağ** kanala kaydeder; CPU'da ağır diarization olmadan *"Ben vs Karşı Taraf"* ayrımı sağlar.
  - **Cihaz seçici & dayanıklılık:** Panelden mikrofon ve sistem sesi aygıtı seçimi, kayıt sırasında kopan ses kolunu kurtarma ve tanı amaçlı ses boşluğu loglama.
  - **Spontan çağrı algılama:** Meet, Zoom, Teams, Discord, Slack vb. uygulamalar mikrofonu aldığında algılar; varsayılan olarak (`auto_start_calls = false`) kaydetmeden önce sorar.
  - **OBS Studio (opsiyonel):** Yerleşik `obs-websocket` v5 (OBS 28+) desteği.
- **Donanıma Göre Whisper Profilleri (`faster-whisper` + API):**
  - NVIDIA GPU/VRAM'i otomatik algılar (`auto`): GPU'suz laptopta (`i5-12500` vb.) `cpu-fast` (`small`, `int8`), RTX 3060 Ti (8 GB) gibi GPU'larda `gpu-fast` (`large-v3-turbo`, `cuda`, `float16`) seçer.
  - **Ayrı süreçte lokal transkripsiyon:** Yerel Whisper ayrı bir alt süreçte (`zabit.transcribers.worker`) koşar ve bitince kapanarak RAM/VRAM'i işletim sistemine geri verir; arka plandaki daemon belleği şişmez.
  - Silero VAD (`vad_filter=True`) sessizlikleri atlayıp halüsinasyonu önler.
  - İsteğe bağlı OpenAI-uyumlu API (Groq, OpenAI veya self-hosted GPU sunucusu).
- **Limit Korumalı Çoklu Özetleyici (Fallback):**
  - `claude` limiti dolarsa sırayla `codex`, yerel `ollama` veya `openai-api` motorlarına geçer.
  - Whisper çıktısı hemen `.transcript.txt` olarak önbelleklenir; yeniden işleme mevcut notu yerinde günceller; tüm LLM'ler başarısız olsa bile ham transkript `Inbox` altına taslak olarak kaydedilir.
- **Piksel Çizim Gece Paneli + Klasik Panel + Sistem Tepsisi:**
  - **Ana panel (`http://127.0.0.1:8765/`):** Yerleşik yazı tipleriyle tamamen çevrimdışı çalışan piksel çizim oda. Odanın ışığı Zabıt'ın ne yaptığını gösterir, eşyalar ayar sekmelerini açar (`Notes`, `History`, `Calendar`, `Audio`, `Transcript`, `Vault, summary`, `Privacy`, `Problems`), boşta monitörde sonsuz çatı hikayesi oynar.
  - **Canlı kayıt araçları:** Çift kanallı canlı ses izi (üstte sen, altta karşı taraf), özette önceliklendirilen canlı toplantı notları, an işaretleme ("Mark moment"), TR/EN arayüz seçimi, canlı gizlilik rozeti ve tek tıkla offline modu.
  - **Uygulama penceresi & klasik panel:** `zabit ui` Chromium/Edge/Brave varsa yerel `--app` penceresi açar (`--browser-tab` tarayıcı sekmesi zorlar). Klasik panel aynı adreste `/classic` yolunda çalışır.
- **Obsidian / Markdown Entegrasyonu:**
  - `date`, `created`, `modified`, `status: active` alanlı YAML frontmatter, katlanabilir `<details>` ham transkript ve `Pending-Tasks.md` onay kuyruğu.

## Hızlı Kurulum

### Linux (CPU)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[cpu,tray,calendar]"
zabit ui
```

### Windows (NVIDIA GPU — ör. RTX 3060 Ti)
```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[cuda,windows,tray,calendar]"
zabit ui
```

> OBS Studio kullanacaksan `obs` ekstrasını ekle: `pip install -e ".[obs]"`.

## Temel Komutlar

```bash
zabit doctor            # Donanım, GPU/VRAM, ses kaynakları ve araç kontrolü
zabit profiles          # Hazır Whisper profilleri
zabit ui                # Yerel gece panelini aç (127.0.0.1:8765; klasik: /classic)
zabit daemon            # Takvim izleyici + çağrı algılama + sistem tepsisi + web paneli
zabit toggle            # Çalışan daemon/ui kaydını başlat/durdur (kısayol için)
zabit record --process  # Manuel kaydet ve bitince işle
zabit process kayit.mp4 --title "Haftalık" --dry-run
```

## Masaüstü Kısayolu ve Açılışta Otomatik Başlatma

- **Masaüstü başlatıcı & küresel kısayol (`zabit toggle`):**
  - **Linux:** `bash scripts/install-linux-desktop.sh` (`.desktop` başlatıcı + simge; `zabit toggle` komutunu ör. `Super+Alt+Z` kısayoluna bağlayabilirsin)
  - **Windows:** `powershell -ExecutionPolicy Bypass -File scripts\install-windows-desktop.ps1` (Başlat Menüsü + `Ctrl+Alt+Z` kısayolu)
- **Açılışta otomatik başlatma:**
  - **Linux (`systemd --user`):** `bash scripts/install-linux-systemd.sh`
  - **Windows (Başlangıç klasörü):** `powershell -ExecutionPolicy Bypass -File scripts\install-windows-startup.ps1`

### Terminalden tek kelimeyle kayıt (Windows)

```powershell
pwsh -File scripts\install-windows-shell.ps1 -Alias zb
```

Makineye özel değerleri `.env` dosyasına yazar (git'e girmez), `ZABIT_HOME`
değişkenini kurar ve PowerShell profiline işaretli bir blok ekler. Yeni kabukta:

```
zb                 # kaydı başlat (tekrar yazınca durur ve özet koşar)
zb "Haftalık"      # başlıkla başlat
zb durum           # durum, aşama, kanal seviyeleri, işlenmemiş kayıtlar
zb kurtar          # ölen daemon'dan kalan kaydı işle
zb son             # en son toplantı notunu aç
zb panel           # yerel kontrol paneli
zb kapat           # arka plandaki daemon'u durdur
```

İlk `zb` daemon yoksa onu da kaldırır; böylece kayıt, onu başlatan terminal
kapansa da sürer.

### Kayıt üst sınırı

Kimsenin durdurmadığı kaydın kendiliğinden bir sonu yoktur: çağrı gözcüsü
yalnız kendi başlattığı kaydı durdurur, elle başlatılan kayıt saatte ~219 MB
büyümeye devam eder. `[recorder] max_recording_minutes` (varsayılan 240, `0`
kapatır) böyle bir kaydı durdurup özetler; `remind_every_minutes` kayıt
sürerken hatırlatma gönderir. İkisi de daemon'un içinde koştuğu için çağrı
kayıtlarını da kapsar.

### Arka arkaya toplantılar

Önceki kayıt hâlâ yazıya dökülürken ya da özetlenirken yeni kayıt başlatılabilir.
Kayıtlar bitiş sırasıyla ve teker teker işlenir; GPU'da aynı anda tek Whisper
modeli durur.

## Test ve Geliştirme

Zabıt, ses kaydı/kurtarma, offline gizlilik sınırları, ayrı süreçte Whisper işçisi, çoklu LLM fallback, kasa yazımı, takvim izleme ve hem Gece Paneli hem Klasik Paneli kapsayan 230+ birim testiyle gelir. GitHub Actions CI her PR ve push'ta **Ubuntu ve Windows** üzerinde **Python 3.11 ve 3.12** ile otomatik çalışır.

```bash
pip install -e ".[dev]"
pytest -v
```

- Platforma veya isteğe bağlı pakete özgü testler (ör. yalnızca Windows'a özel kontroller veya `numpy` gerektiren işçi testleri) ilgili ortamda değilse otomatik atlanır.
- Gece Paneli arayüzü (`src/zabit/night/*.js`) derleme adımı gerektirmeyen düz tarayıcı JavaScript'idir; sözdizimi doğrulaması için:
  ```bash
  node --check src/zabit/night/*.js
  ```

Katkı kuralları için [CONTRIBUTING.md](CONTRIBUTING.md) dosyasına bakabilirsin.

## Gizlilik Sınırı, Tamamen Offline Mod ve Katılımcı Rızası

Ses kaydının cihazda kalması, harici LLM özetleyici açıkken **transkript metninin de cihazda kaldığı anlamına gelmez**. Hangi verinin dışarı çıktığı seçtiğin motora bağlıdır:

| Bileşen / Motor | Dışarı Veri Çıkar mı? | Gönderilen Veri |
| --- | --- | --- |
| **Ses kaydı** (PipeWire / WASAPI / OBS) | Hayır | Yok (yerel diskte kalır) |
| **Yerel `faster-whisper`** (varsayılan) | Hayır | Yok (CPU/CUDA yerel) |
| **Whisper API** (isteğe bağlı) | **Evet** | Kayıtlı ses dosyası → seçilen Whisper API uç noktası |
| **Özetleyici: Yok / Yalnız Taslak** | Hayır | Yok (%100 offline; `.transcript.txt` ve taslak not `Inbox/` altına yazılır) |
| **Özetleyici: `ollama`** (yerel) | Hayır | Yok (%100 offline yerel Ollama) |
| **Özetleyici: `claude` / `codex` / `openai-api`** | **Evet** | **Toplantı transkript metni** → ilgili harici LLM sağlayıcısı |
| **Google Calendar** (isteğe bağlı) | Yalnız takvim verisi | Salt okunur OAuth2 (`calendar.readonly`); ses/transkript gönderilmez |

- **%100 Offline Çalışma:** `--offline` bayrağı, Web UI onay kutusu veya `[general] offline = true` ile açılır. Tüm LLM'ler (yerel Ollama dahil) atlanır ve transkript taslağı `Inbox/` altına yazılır; Whisper API, model indirme, Google Takvim, uzak OBS ve `beyin.py sync` kapanır. Whisper modelini önce bir kez offline mod kapalıyken indir. Yerel Ollama ile özet istiyorsan offline modu kapalı bırak, `provider = "ollama"` ve `fallback_providers = []` ayarla.
- **Katılımcı Rızası:** Zabıt görüşmeye görünür bir bot olarak katılmadığı için karşı taraf otomatik kayıt bildirimi almaz. Kayıt öncesi katılımcıları bilgilendirmek ve yürürlükteki yasalara/kurum kurallarına uygun rıza almak kullanıcının sorumluluğundadır.

## Lisans

MIT — ayrıntılar için [LICENSE](LICENSE).
