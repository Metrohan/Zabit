"""Where a run's artefacts go, and that an older layout keeps working.

Until 28 Dec 2026 a transcript lived beside its audio as `<name>.wav.transcript.txt`,
there was no summary copy, and the daemon wrote no log at all. Moving those must
not make Zabit re-transcribe an hour of audio or report a finished meeting as
unprocessed, so the old location still wins when a file is actually there.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from zabit import datastore


def _ses(tmp_path: Path, ad: str = "2026-12-28_10-00-00-toplanti.wav") -> Path:
    kayitlar = tmp_path / datastore.RECORDINGS
    kayitlar.mkdir(parents=True, exist_ok=True)
    yol = kayitlar / ad
    yol.write_bytes(b"\0" * 2048)
    return yol


def test_a_transcript_written_by_an_older_version_still_wins(tmp_path: Path):
    ses = _ses(tmp_path)
    eski = datastore.legacy_transcript_path(ses)
    eski.write_text("[00:00] Emre: eski yerde duruyor.", encoding="utf-8")

    bulunan = datastore.transcript_path(ses, tmp_path)
    assert bulunan == eski, "mevcut dosya yerinde birakilmali"
    assert bulunan.read_text(encoding="utf-8").startswith("[00:00]")


def test_a_new_transcript_goes_to_the_transcripts_folder(tmp_path: Path):
    ses = _ses(tmp_path)
    yazilan = datastore.write_transcript(ses, "[00:00] Emre: yeni yer.", tmp_path)

    assert yazilan is not None
    assert yazilan.parent == tmp_path / datastore.TRANSCRIPTS
    assert yazilan.name == "2026-12-28_10-00-00-toplanti.txt"
    assert datastore.transcript_path(ses, tmp_path) == yazilan
    assert not datastore.legacy_transcript_path(ses).exists()


def test_an_empty_transcript_is_written_too(tmp_path: Path):
    """Otherwise the orphan scan reports the same recording forever."""
    ses = _ses(tmp_path)
    yazilan = datastore.write_transcript(ses, "", tmp_path)
    assert yazilan is not None and yazilan.exists()
    assert yazilan.read_text(encoding="utf-8") == ""
    assert datastore.transcript_path(ses, tmp_path).exists()


def test_the_summary_copy_is_dated_and_points_at_the_vault_note(tmp_path: Path):
    kopya = datastore.write_summary_copy(
        tmp_path,
        title="Zabıt Zincir Doğrulaması",
        markdown="## Yonetici Ozeti\n- Karar alindi.",
        note_path=Path("C:/kasa/Toplantilar/2026-12-28-zabit.md"),
        when=datetime(2026, 12, 28, 14, 2, 3),
    )
    assert kopya is not None
    assert kopya.parent == tmp_path / datastore.SUMMARIES
    assert kopya.name.startswith("2026-12-28_14-02-03-")
    govde = kopya.read_text(encoding="utf-8")
    assert "2026-12-28-zabit.md" in govde, "kopya hangi nota karsilik geldigini soylemeli"
    assert "Karar alindi." in govde


def test_the_log_is_one_file_per_day_and_appends(tmp_path: Path):
    gun = datetime(2026, 12, 28, 9, 30, 0)
    datastore.append_log(tmp_path, "Kontrol paneli: http://127.0.0.1:8765", gun)
    datastore.append_log(tmp_path, "Kayit 45 dakikadir suruyor.", gun.replace(hour=10, minute=15))
    datastore.append_log(tmp_path, "Ertesi gun.", gun.replace(day=29))

    bugun = datastore.log_path(tmp_path, gun)
    assert bugun.parent == tmp_path / datastore.LOGS
    assert bugun.name == "zabit-2026-12-28.log"
    satirlar = bugun.read_text(encoding="utf-8").splitlines()
    assert len(satirlar) == 2, "ayni gunun satirlari ayni dosyada birikmeli"
    assert satirlar[0].startswith("[09:30:00] ")
    assert satirlar[1].startswith("[10:15:00] ")
    assert datastore.log_path(tmp_path, gun.replace(day=29)).exists()


def test_logging_never_breaks_a_run(tmp_path: Path):
    """A log that cannot be written is not a reason to lose a meeting."""
    engel = tmp_path / datastore.LOGS
    engel.write_text("bu bir dosya, klasor degil", encoding="utf-8")
    datastore.append_log(tmp_path, "yazilamayacak")  # must not raise

    # Same for the summary copy: a file where its folder should be.
    ozetler = tmp_path / datastore.SUMMARIES
    ozetler.write_text("bu da dosya", encoding="utf-8")
    assert datastore.write_summary_copy(tmp_path, title="x", markdown="y") is None

    # And a path the OS will not accept at all.
    assert datastore.write_summary_copy(Path("olmayan\0yol"), title="x", markdown="y") is None


def test_audio_transcript_and_summary_land_in_the_same_data_dir(tmp_path: Path, monkeypatch):
    """The three artefacts of one meeting must not drift apart.

    Measured on 28 Dec: transcripts and summaries were moved to the configured
    data directory while the audio kept using the OS default, so a recording
    sat in %LOCALAPPDATA% with its transcript in the repo. Every test passed:
    nothing compared the three paths against each other.
    """
    from zabit.config import AppConfig, GeneralConfig
    from zabit.recorders import default_recording_path

    veri = tmp_path / "depo-ici-veri"
    cfg = AppConfig(general=GeneralConfig(data_dir=str(veri)))

    # The OS default must be somewhere else, or this test cannot fail.
    monkeypatch.setattr("zabit.config.default_data_dir", lambda: tmp_path / "isletim-sistemi")

    ses = default_recording_path("Toplanti", data_dir=cfg.resolve_data_dir())
    assert ses.parent == veri / datastore.RECORDINGS, f"ses yanlis dizinde: {ses}"

    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_bytes(b"\0" * 2048)
    transkript = datastore.write_transcript(ses, "[00:00] Emre: tek dizin.", cfg.resolve_data_dir())
    ozet = datastore.write_summary_copy(cfg.resolve_data_dir(), title="Toplanti", markdown="## Ozet")

    assert transkript is not None and ozet is not None
    kokler = {ses.parent.parent, transkript.parent.parent, ozet.parent.parent}
    assert kokler == {veri}, f"uc artefakt ayri dizinlere dustu: {kokler}"
