"""Command-line interface for zabit."""

from __future__ import annotations

import argparse
import sys
import time
import webbrowser
from pathlib import Path
from typing import Sequence

from zabit.calendar_watcher import authenticate_google_calendar
from zabit import datastore
from zabit.config import (
    WHISPER_PROFILES,
    AppConfig,
    default_config_path,
    load_config,
    save_config,
)
from zabit.controller import PipelineController, PipelineState
from zabit.daemon import MeetingDaemon
from zabit import app_window
from zabit.desktop_app import is_zabit_panel, open_app_window, show_running_window, toggle_running_daemon
from zabit.hardware import detect_hardware
from zabit.privacy import check_recorder_allowed, privacy_status
from zabit.recorders import create_recorder, default_recording_path, describe_channel_levels
from zabit.recorders.linux_pipewire import detect_linux_audio_sources
from zabit.summarizer import summarize_with_fallback
from zabit.transcribers import (
    create_transcriber,
    format_transcript,
    transcribe_audio,
)
from zabit.vault_writer import list_vault_projects, write_to_vault
from zabit.web_ui import WebUIServer


def _load(args: argparse.Namespace, cfg_path: Path) -> AppConfig:
    cfg = load_config(cfg_path)
    cfg.offline_forced = getattr(args, "offline", False)
    return cfg


def _print_privacy(cfg: AppConfig) -> None:
    mode = " (offline mode: no LLM, draft only)" if cfg.is_offline else ""
    print(f"[privacy] {privacy_status(cfg)['label']}{mode}")


def _cmd_doctor(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = _load(args, cfg_path)
    hw = detect_hardware(cfg.claude.command)
    resolved = cfg.resolve_whisper(gpu=hw.gpu, detect_gpu=False)

    print("=== zabit doctor ===")
    _print_privacy(cfg)
    print(f"OS              : {hw.os_name} ({hw.cpu_cores} çekirdek)")
    if hw.gpu:
        print(f"GPU             : {hw.gpu.name} ({hw.gpu.vram_mb} MB VRAM)")
    else:
        print("GPU             : NVIDIA GPU yok (CPU modu)")
    print(f"Önerilen profil : {hw.recommended_profile} ({hw.recommended_compute_type})")
    print(
        f"Aktif Whisper   : backend={resolved.backend} | profile={resolved.profile} | "
        f"model={resolved.model if resolved.backend == 'local' else resolved.api_model} | "
        f"device={resolved.device} | compute={resolved.compute_type}"
    )
    print(f"ffmpeg          : {hw.ffmpeg_path or 'YOK (kurulmalı)'}")
    print(f"ffprobe         : {hw.ffprobe_path or 'YOK (kurulmalı)'}")
    print(f"claude CLI      : {hw.claude_path or 'YOK (kurulmalı)'}")
    print(f"Ses kaydedici   : backend={cfg.recorder.backend}")
    if hw.os_name == "linux":
        mic, monitor = detect_linux_audio_sources()
        print(f"  Mic kaynağı   : {mic or 'bulunamadı'}")
        print(f"  Sistem monitör: {monitor or 'bulunamadı (tek kanal düşer)'}")
    print(f"Config dosyası  : {cfg_path} ({'var' if cfg_path.exists() else 'henüz yok -> init çalıştır'})")
    vault_ok = cfg.vault.path.is_dir()
    print(f"Notes vault     : {cfg.vault.path} ({'bulundu' if vault_ok else 'BULUNAMADI'})")
    if vault_ok:
        projects = list_vault_projects(cfg.vault)
        print(f"Proje sayısı    : {len(projects)} ({', '.join(projects[:8])}{'...' if len(projects) > 8 else ''})")
    return 0


def _cmd_profiles(_args: argparse.Namespace) -> int:
    print("Hazır Whisper profilleri:")
    for name, prof in WHISPER_PROFILES.items():
        print(
            f"  - {name:<13} model={prof.model:<14} device={prof.device:<4} "
            f"compute={prof.compute_type:<7} | {prof.description}"
        )
    print("  - auto          donanıma göre otomatik (GPU varsa gpu-fast, yoksa cpu-fast)")
    print("  - custom        config/CLI ile manuel model + device + compute_type")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    if cfg_path.exists() and not args.force:
        print(f"Config zaten var: {cfg_path} (üzerine yazmak için --force kullan)")
        return 1

    hw = detect_hardware()
    cfg = AppConfig()
    if args.vault:
        cfg.vault.path = Path(args.vault).expanduser()
    if args.self_name:
        cfg.general.self_name = args.self_name
    if args.profile:
        cfg.whisper.profile = args.profile

    saved = save_config(cfg, cfg_path)
    resolved = cfg.resolve_whisper(gpu=hw.gpu, detect_gpu=False)
    print(f"Config oluşturuldu: {saved}")
    print(
        f"Algılanan donanım: {hw.gpu.name if hw.gpu else 'CPU'} → "
        f"profil={resolved.profile} (model={resolved.model}, device={resolved.device}, compute={resolved.compute_type})"
    )
    return 0


def _cmd_process(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = _load(args, cfg_path)

    if args.backend:
        cfg.whisper.backend = args.backend
    if args.profile:
        cfg.whisper.profile = args.profile
    if args.model:
        cfg.whisper.model = args.model
    if args.device:
        cfg.whisper.device = args.device
    if args.compute_type:
        cfg.whisper.compute_type = args.compute_type
    if args.no_dual_channel:
        cfg.whisper.dual_channel = False
    if args.self_name:
        cfg.general.self_name = args.self_name
    if args.language:
        cfg.general.language = args.language

    audio_path = Path(args.audio).expanduser()
    if not audio_path.exists():
        print(f"Hata: dosya bulunamadı: {audio_path}", file=sys.stderr)
        return 1

    if cfg.is_offline and args.backend == "api":
        print("[privacy] --backend api ignored in offline mode; using local Whisper.")
    _print_privacy(cfg)
    resolved = cfg.resolve_whisper()
    transcript_cache = datastore.transcript_path(audio_path, cfg.resolve_data_dir())
    if transcript_cache.exists() and not getattr(args, "retranscribe", False):
        print(f"[1/3] Önbellekteki transkript kullanılıyor: {transcript_cache}")
        transcript_text = transcript_cache.read_text(encoding="utf-8")
        seg_count_label = f"{len(transcript_text.splitlines())} satır (önbellek)"
    else:
        print(
            f"[1/3] Transkripsiyon başlıyor "
            f"(backend={resolved.backend}, profile={resolved.profile}, "
            f"model={resolved.model if resolved.backend == 'local' else resolved.api_model}, "
            f"device={resolved.device}, compute={resolved.compute_type})..."
        )
        transcriber = create_transcriber(resolved)
        segments = transcribe_audio(
            transcriber,
            audio_path,
            language=cfg.general.language,
            dual_channel=resolved.dual_channel,
            self_name=cfg.general.self_name,
        )
        transcript_text = format_transcript(segments)
        seg_count_label = f"{len(segments)} segment"
        datastore.write_transcript(audio_path, transcript_text, cfg.resolve_data_dir())

    if not transcript_text.strip():
        print("Uyarı: Ses dosyasında konuşma metni bulunamadı.", file=sys.stderr)
        return 1

    attendees = [a.strip() for a in (args.attendees or "").split(",") if a.strip()]
    metadata = datastore.load_meeting(audio_path, cfg.resolve_data_dir())
    metadata.title = args.title or metadata.title
    metadata.date = args.date or metadata.date
    metadata.attendees = attendees or metadata.attendees
    metadata.description = args.description or metadata.description
    known_projects = list_vault_projects(cfg.vault)

    chain_label = " -> ".join([cfg.claude.provider, *cfg.claude.fallback_providers])
    if cfg.is_offline:
        chain_label = "offline draft (no LLM)"
    print(f"[2/3] Özetleniyor ({seg_count_label}, {len(known_projects)} proje, zincir: {chain_label})...")
    summary = summarize_with_fallback(
        transcript_text,
        metadata,
        cfg.claude,
        self_name=cfg.general.self_name,
        known_projects=known_projects,
        language=cfg.general.language,
        offline=cfg.is_offline,
    )
    if summary.provider_used:
        print(f"      Kullanılan özetleyici: {summary.provider_used}")

    if args.dry_run:
        print("\n=== DRY RUN — ÖZET ===")
        print(f"Eşleşen proje: {summary.project}")
        print(summary.summary_markdown)
        print(f"\nOnay kuyruğuna eklenecek görev sayısı ({cfg.general.self_name}): {len(summary.my_tasks)}")
        for t in summary.my_tasks:
            print(f"  - [ ] {t.title} | deadline: {t.deadline} | {t.description}")
        return 0

    print("[3/3] Kasaya yazılıyor...")
    report = write_to_vault(
        cfg.vault,
        metadata,
        summary,
        transcript_text,
        do_sync=False if args.no_sync or cfg.is_offline else None,
        language=cfg.general.language,
        replace=datastore.replaceable_note(audio_path, cfg.resolve_data_dir()),
    )
    datastore.save_meeting(audio_path, metadata, cfg.resolve_data_dir(), note_path=report.note_path)
    print(f"Toplantı notu : {report.note_path}")
    if report.queue_path:
        print(f"Görev kuyruğu : {report.queue_path} (+{report.tasks_added} görev)")
    else:
        print("Görev kuyruğu : eklenen yeni görev yok")
    print(f"Vault sync    : {report.sync_message}")
    return 0


def _cmd_record(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = _load(args, cfg_path)
    if args.recorder:
        cfg.recorder.backend = args.recorder

    try:
        check_recorder_allowed(cfg)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    _print_privacy(cfg)
    recorder = create_recorder(cfg.recorder)
    out_path = (
        Path(args.output).expanduser()
        if args.output
        else default_recording_path(args.title, ext=".wav", data_dir=cfg.resolve_data_dir())
    )
    session = recorder.start(out_path)
    print(f"Kayıt başladı: backend={session.backend}, kanal={session.channels}, hedef={session.output_path}")
    mic_name = getattr(recorder, "selected_mic", None)
    loopback_name = getattr(recorder, "selected_loopback", None)
    if mic_name or loopback_name:
        print(f"      Mikrofon    : {mic_name or '(varsayılan)'}")
        print(f"      Sistem sesi : {loopback_name or '(varsayılan)'}")
    for name, side in (getattr(recorder, "side_files", None) or {}).items():
        print(f"      Ek cikis    : {name} -> {side.name}")
    for name, why in (getattr(recorder, "skipped_loopbacks", None) or {}).items():
        print(f"      [ATLANDI]   : {name} ({why})")

    try:
        if args.duration and args.duration > 0:
            print(f"{args.duration} saniye kaydediliyor (erken durdurmak için Ctrl+C)...")
            time.sleep(args.duration)
        else:
            print("Kaydı durdurmak için Enter'a bas (veya Ctrl+C)...")
            input()
    except (KeyboardInterrupt, EOFError):
        pass

    final_path = recorder.stop()
    size_kb = final_path.stat().st_size / 1024
    print(f"Kayıt durduruldu: {final_path} ({size_kb:.1f} KB)")
    levels = describe_channel_levels(recorder)
    if levels:
        print(levels)
    gaps = getattr(recorder, "gaps", None)
    for line in gaps.take() if gaps is not None else ():
        print(f"      {line}")
        datastore.append_log(cfg.resolve_data_dir(), line)

    if args.process:
        args.audio = str(final_path)
        return _cmd_process(args)
    return 0


def _cmd_calendar_auth(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = _load(args, cfg_path)
    if cfg.is_offline:
        print("Offline mode is on: Google sign-in is disabled.", file=sys.stderr)
        return 1
    creds_file = Path(args.credentials).expanduser() if args.credentials else cfg.calendar.credentials_file
    token_file = cfg.calendar.token_file
    authenticate_google_calendar(creds_file, token_file)
    print(f"Google Calendar (salt okunur) yetkilendirmesi tamamlandı: {token_file}")
    return 0


def _cmd_daemon(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = _load(args, cfg_path)
    if args.no_calendar:
        cfg.calendar.enabled = False
    if args.recorder:
        cfg.recorder.backend = args.recorder
    if args.profile:
        cfg.whisper.profile = args.profile
    if args.backend:
        cfg.whisper.backend = args.backend

    _print_privacy(cfg)
    daemon = MeetingDaemon(cfg, config_path=cfg_path)
    try:
        daemon.run(with_tray=not args.no_tray, with_ui=not args.no_ui, ui_port=args.port)
    except RuntimeError as exc:
        # A second daemon on a taken port is an ordinary answer, not a crash:
        # measured 28 Dec, it printed a traceback at the person who typed a
        # command twice.
        print(f"[zabit] {exc}")
        return 1
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = _load(args, cfg_path)
    _print_privacy(cfg)
    controller = PipelineController(cfg)
    server = WebUIServer(controller, config_path=cfg_path, port=args.port)
    try:
        url = server.start()
    except RuntimeError as exc:
        # The port being taken usually means the panel the person wants is
        # already running on it. Closing the window does not stop Zabıt, so the
        # shortcut is clicked again with no console to read an error in
        # (measured 29 Dec: it exited 1 and showed nothing). Show the running one.
        if not args.no_browser and is_zabit_panel(server.url):
            if not args.browser_tab and show_running_window(cfg_path.parent):
                print(f"Zabıt zaten çalışıyor, penceresi öne getirildi: {server.url}")
                return 0
            if not args.browser_tab and app_window.available():
                # The running one has no window of its own (a daemon): this
                # process becomes its window, and there is only ever one.
                if not app_window.focus_viewer(cfg_path.parent):
                    app_window.run_viewer(
                        server.url, storage_dir=cfg.resolve_data_dir() / "window", config_dir=cfg_path.parent
                    )
                return 0
            mode = open_app_window(server.url, force_browser_tab=bool(args.browser_tab))
            print(f"Zabıt zaten çalışıyor, paneli açıldı: {server.url} ({mode})")
            return 0
        print(f"[zabit] {exc}")
        return 1
    print(f"Kontrol paneli hazır: {url} (çıkmak için Ctrl+C)")
    if not args.no_browser and not args.browser_tab and app_window.available():
        # Zabıt's own window: closing it ends Zabıt, except that work under way
        # is finished first with the window hidden.
        def busy() -> bool:
            return controller.state != PipelineState.IDLE or controller.processing_count > 0

        def hidden() -> None:
            controller.notifier.info(
                "Zabıt arkada çalışıyor",
                "Kayıt ya da yazıya dökme sürüyor; bitince Zabıt kapanır. Pencere için Zabıt'ı yeniden aç.",
            )

        app_window.run_window(
            url,
            storage_dir=cfg.resolve_data_dir() / "window",
            busy=busy,
            on_hidden=hidden,
            register_show=lambda show: setattr(server, "show_window", show),
            must_stay=lambda: controller.awaiting_type,
        )
        server.stop()
        return 0
    if not args.no_browser:
        mode = open_app_window(url, force_browser_tab=bool(args.browser_tab))
        print(f"Pencere açıldı: {mode}")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        server.stop()
    return 0


def _cmd_toggle(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config).expanduser() if args.config else default_config_path()
    action = toggle_running_daemon(cfg_path.parent, title=args.title)
    print(f"zabit toggle: {action}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zabit",
        description="Toplantı ses kaydı, Whisper transkripsiyonu, çoklu LLM özeti ve Obsidian/Markdown aktarımı.",
    )
    parser.add_argument("--config", help="Özel config.toml yolu")
    offline_help = "No-LLM draft only; zero outbound network calls"
    parser.add_argument("--offline", action="store_true", help=offline_help)
    # Also accepted after the subcommand; SUPPRESS keeps it from undoing the global flag.
    offline_parent = argparse.ArgumentParser(add_help=False)
    offline_parent.add_argument("--offline", action="store_true", default=argparse.SUPPRESS, help=offline_help)
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", parents=[offline_parent], help="Donanım, araç ve kasa bağlantı kontrolü")
    p_doc.set_defaults(func=_cmd_doctor)

    p_prof = sub.add_parser("profiles", help="Hazır Whisper profillerini listele")
    p_prof.set_defaults(func=_cmd_profiles)

    p_init = sub.add_parser("init", help="Donanımı algılayıp config.toml oluştur")
    p_init.add_argument("--vault", help="Obsidian / Markdown kasa yolu")
    p_init.add_argument("--self-name", help="Toplantıda kendi adın (varsayılan: Me)")
    p_init.add_argument("--profile", help="Whisper profili (varsayılan: auto)")
    p_init.add_argument("--force", action="store_true", help="Var olan config.toml üzerine yaz")
    p_init.set_defaults(func=_cmd_init)

    p_proc = sub.add_parser("process", parents=[offline_parent], help="Bir ses/video dosyasını transkribe edip kasaya aktar")
    p_proc.add_argument("audio", help="Ses veya video dosyası (.wav, .m4a, .mp3, .mp4, .mkv)")
    p_proc.add_argument("--title", help="Toplantı başlığı")
    p_proc.add_argument("--date", help="Toplantı tarihi (YYYY-MM-DD)")
    p_proc.add_argument("--attendees", help="Virgülle ayrılmış katılımcı adları")
    p_proc.add_argument("--description", help="Kısa toplantı açıklaması")
    p_proc.add_argument("--backend", choices=["local", "api"], help="Whisper backend override")
    p_proc.add_argument(
        "--profile",
        choices=["auto", "cpu-fast", "cpu-balanced", "gpu-fast", "gpu-max", "custom"],
        help="Whisper profili override",
    )
    p_proc.add_argument("--model", help="Whisper model override (tiny|base|small|medium|large-v3-turbo|large-v3)")
    p_proc.add_argument("--device", choices=["auto", "cpu", "cuda"], help="Cihaz override")
    p_proc.add_argument("--compute-type", help="Compute type override (auto|int8|float16|int8_float16)")
    p_proc.add_argument("--language", help="Konuşma dili (varsayılan: tr; otomatik için auto)")
    p_proc.add_argument("--self-name", help="Sol kanal / kendi adın override")
    p_proc.add_argument("--no-dual-channel", action="store_true", help="Stereo kanalları ayırma")
    p_proc.add_argument("--retranscribe", action="store_true", help="Önbellekteki .transcript.txt olsa bile Whisper'ı yeniden çalıştır")
    p_proc.add_argument("--no-sync", action="store_true", help="Yazım sonrası beyin.py sync çalıştırma")
    p_proc.add_argument("--dry-run", action="store_true", help="Kasaya yazmadan terminalde göster")
    p_proc.set_defaults(func=_cmd_process)

    p_rec = sub.add_parser("record", parents=[offline_parent], help="Mikrofon + sistem sesini kaydet (isteğe bağlı hemen işle)")
    p_rec.add_argument("--recorder", choices=["native", "obs"], help="Ses kayıt motoru override")
    p_rec.add_argument("--output", help="Çıktı dosya yolu (varsayılan: yerel recordings klasörü)")
    p_rec.add_argument("--duration", type=float, help="Sabit kayıt süresi (saniye); verilmezse Enter ile durur")
    p_rec.add_argument("--title", help="Toplantı başlığı")
    p_rec.add_argument("--date", help="Toplantı tarihi (YYYY-MM-DD)")
    p_rec.add_argument("--attendees", help="Virgülle ayrılmış katılımcı adları")
    p_rec.add_argument("--description", help="Kısa toplantı açıklaması")
    p_rec.add_argument("--process", action="store_true", help="Kayıt bitince hemen transkribe et ve özetle")
    p_rec.add_argument("--backend", choices=["local", "api"], help="Whisper backend override (--process ile)")
    p_rec.add_argument(
        "--profile",
        choices=["auto", "cpu-fast", "cpu-balanced", "gpu-fast", "gpu-max", "custom"],
        help="Whisper profili override (--process ile)",
    )
    p_rec.add_argument("--model", help="Whisper model override")
    p_rec.add_argument("--device", choices=["auto", "cpu", "cuda"], help="Cihaz override")
    p_rec.add_argument("--compute-type", help="Compute type override")
    p_rec.add_argument("--language", help="Konuşma dili")
    p_rec.add_argument("--self-name", help="Sol kanal / kendi adın override")
    p_rec.add_argument("--no-dual-channel", action="store_true", help="Stereo kanalları ayırma")
    p_rec.add_argument("--no-sync", action="store_true", help="Yazım sonrası beyin.py sync çalıştırma")
    p_rec.add_argument("--dry-run", action="store_true", help="Kasaya yazmadan terminalde göster")
    p_rec.set_defaults(func=_cmd_record)

    p_cal = sub.add_parser("calendar-auth", parents=[offline_parent], help="Google Calendar salt-okunur OAuth2 girişi yap")
    p_cal.add_argument("--credentials", help="Google Desktop OAuth credentials.json yolu")
    p_cal.set_defaults(func=_cmd_calendar_auth)

    p_dae = sub.add_parser("daemon", parents=[offline_parent], help="Takvim izleyici + sistem tepsisi arka plan servisini başlat")
    p_dae.add_argument("--no-tray", action="store_true", help="Sistem tepsisi olmadan çalıştır")
    p_dae.add_argument("--no-ui", action="store_true", help="Yerel web kontrol panelini başlatma")
    p_dae.add_argument("--port", type=int, default=8765, help="Yerel web panel portu (varsayılan: 8765)")
    p_dae.add_argument("--no-calendar", action="store_true", help="Google Calendar polling kapalı başlat")
    p_dae.add_argument("--recorder", choices=["native", "obs"], help="Ses kayıt motoru override")
    p_dae.add_argument("--backend", choices=["local", "api"], help="Whisper backend override")
    p_dae.add_argument(
        "--profile",
        choices=["auto", "cpu-fast", "cpu-balanced", "gpu-fast", "gpu-max", "custom"],
        help="Whisper profili override",
    )
    p_dae.set_defaults(func=_cmd_daemon)

    p_ui = sub.add_parser("ui", parents=[offline_parent], help="Yerel web kontrol panelini aç (varsayılan: native --app penceresi)")
    p_ui.add_argument("--port", type=int, default=8765, help="Yerel port (varsayılan: 8765)")
    p_ui.add_argument("--no-browser", action="store_true", help="Pencereyi otomatik açma")
    p_ui.add_argument("--browser-tab", action="store_true", help="Native --app penceresi yerine tarayıcı sekmesinde aç")
    p_ui.set_defaults(func=_cmd_ui)

    p_tog = sub.add_parser("toggle", help="Çalışan zabit daemon/ui kaydını başlat/durdur (global kısayol için)")
    p_tog.add_argument("--title", help="Başlatılırsa toplantı başlığı")
    p_tog.set_defaults(func=_cmd_toggle)

    return parser


def _force_utf8_console() -> None:
    r"""Keep the CLI usable on consoles whose encoding cannot hold Turkish text.

    Every user-facing string here is Turkish, so a console on a legacy code page
    raises `UnicodeEncodeError` on the first `print` containing a character
    outside it. The failure is worse than cosmetic: `zabit doctor` crashes
    halfway through its report, and `zabit process` can finish transcribing and
    summarizing a meeting and then die while printing the path it just wrote.

    Measured on Windows 11, cp1252 console (Git Bash):
    `UnicodeEncodeError: 'charmap' codec can't encode character '\u0131'`
    raised from `_cmd_doctor`.

    Reconfiguring the streams to UTF-8 fixes it; `errors="replace"` keeps a
    terminal that still cannot render a glyph from taking the command down.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
