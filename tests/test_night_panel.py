"""The night panel: its page, its sound trace, marks, gaps, errors and calendar."""

import array
import json
import re
import time
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from zabit import audio_devices, datastore, meeting_types, night_panel
from zabit.calendar_watcher import CalendarSignInNeeded
from zabit.config import AppConfig, CalendarConfig, GeneralConfig, VaultConfig, load_config
from zabit.controller import PipelineController, PipelineState
from zabit.daemon import MeetingDaemon
from zabit.models import Segment, SummaryResult
from zabit.recorders.base import RecordingSession
from zabit.recorders.gaps import GapLog, parse_gap
from zabit.web_ui import WebUIServer

NIGHT = Path(night_panel.__file__).parent / "night"


class _Quiet:
    def info(self, title, body):
        return

    def prompt_start_recording(self, *_args):
        return False


class _Recorder:
    SILENCE_PEAK = 150
    WEAK_RMS_DB = -50.0

    def __init__(self):
        self.gaps = GapLog()
        self.health_problem = None
        self.channel_peaks = {"mic": 20000, "system": 20000}
        self.channel_rms_db = {"mic": -20.0, "system": -20.0}
        self.live_levels = {"mic": (20000, -8.0), "system": (300, -60.0)}

    def start(self, output_path=None):
        self.path = output_path
        return RecordingSession(output_path, "stub", datetime.now(), 2)

    def stop(self):
        with wave.open(str(self.path), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(1000)
            wf.writeframes(b"\0" * 4000 * 65)
        return self.path


@pytest.fixture
def panel(tmp_path):
    cfg = AppConfig(
        general=GeneralConfig(language="tr", data_dir=str(tmp_path / "data")),
        vault=VaultConfig(path=tmp_path / "vault", auto_sync=False),
        calendar=CalendarConfig(
            enabled=False, credentials_file=tmp_path / "c.json", token_file=tmp_path / "t.json"
        ),
    )
    (tmp_path / "vault").mkdir()
    seen = {"notes": [], "fail": False, "recorder": None}

    def recorder(_cfg):
        seen["recorder"] = _Recorder()
        return seen["recorder"]

    def summarize(_text, meta, _projects):
        seen["notes"].append(meta.user_notes)
        if seen["fail"]:
            raise RuntimeError("no provider answered")
        return SummaryResult("inbox", "## Karar\n- x", [], "", "stub")

    ctrl = PipelineController(
        cfg,
        notifier=_Quiet(),
        recorder_factory=recorder,
        transcribe_fn=lambda *_a: [Segment(0, 1, "merhaba", "Me")],
        summarize_fn=summarize,
    )
    server = WebUIServer(ctrl, config_path=tmp_path / "config.toml", port=0)
    server.night._devices_fn = lambda: {"microphones": [{"id": "Mic A"}], "monitors": []}
    url = server.start()
    client = httpx.Client(base_url=url, headers={"X-CSRF-Token": server.csrf_token}, trust_env=False)
    yield ctrl, server, client, seen
    client.close()
    server.stop()


def _finish(ctrl):
    ctrl.stop_and_process(background=False)
    assert ctrl.state == PipelineState.IDLE


def test_page_and_assets_are_served_and_name_no_other_host(panel):
    _ctrl, server, client, _seen = panel
    page = client.get("/")
    assert client.get("/night").text == page.text
    assert "window.ZABIT" not in client.get("/classic").text
    assert page.status_code == 200
    assert server.csrf_token in page.text and "__CSRF_TOKEN__" not in page.text
    for name, kind in night_panel.ASSETS.items():
        got = client.get(f"/night/{name}")
        assert (got.status_code, got.headers["content-type"]) == (200, kind)
        assert got.content == (NIGHT / name).read_bytes()
    assert client.get("/night/../web_ui.py").status_code == 404
    assert client.get("/night/index.html").status_code == 404
    # Everything stays local: nothing in the page may be fetched from elsewhere.
    for name in ("index.html", "runtime.js", "game.js", "scene.js", "panel.js"):
        text = (NIGHT / name).read_text(encoding="utf-8")
        assert not re.findall(r"""(?:src|href)=["']https?:|url\(["']?https?:|fetch\(["']https?:""", text), name


def test_every_field_and_handler_of_the_page_exists_in_the_code():
    html = (NIGHT / "index.html").read_text(encoding="utf-8")
    code = (NIGHT / "panel.js").read_text(encoding="utf-8")
    fields = set(re.findall(r"\{\{ f\.(\w+) \}\}", html)) - {"cevrimdisi"}
    table = code[code.index("const FIELDS = {"):code.index("// The server keeps")]
    assert fields and all(re.search(rf"\b{f}: \[", table) for f in fields)
    loops = set(re.findall(r'as="(\w+)"', html)) | {"f", "y", "t"}
    returned = code[code.index("      return {\n        oda:"):]
    for root in {h.split(".")[0] for h in re.findall(r"\{\{\s*([\w.]+)\s*\}\}", html)} - loops:
        assert re.search(rf"\b{root}\b", returned), root


def test_marks_reach_the_summary_and_the_record(panel):
    ctrl, _server, client, seen = panel
    assert client.post("/api/marks/add", json={"label": "x"}).status_code == 409
    client.post("/api/recording/start", json={"title": "Deneme"})
    first = client.post("/api/marks/add", json={"label": "Karar"}).json()
    second = client.post("/api/marks/add", json={"label": "sil"}).json()
    assert client.post("/api/marks/rename", json={"id": first["id"], "label": "Renk"}).status_code == 200
    assert client.post("/api/marks/remove", json={"id": second["id"]}).status_code == 200
    assert client.post("/api/marks/remove", json={"id": 99}).status_code == 404
    client.post("/api/notes", json={"notes": "not"})
    assert client.get("/api/night/status").json()["night"]["marks"] == [{**first, "label": "Renk"}]
    _finish(ctrl)
    assert seen["notes"] == ["not\n\nİşaretlenen anlar:\n- [00:00:00] Renk"]
    client.post("/api/recording/start", json={})
    assert client.get("/api/night/status").json()["night"]["marks"] == []
    _finish(ctrl)


def test_marks_need_the_csrf_token(panel):
    _ctrl, server, _client, _seen = panel
    got = httpx.post(server.url + "api/marks/add", json={}, trust_env=False)
    assert got.status_code == 403


def test_gaps_are_kept_with_the_recording_and_unknown_is_not_zero(panel):
    ctrl, server, client, seen = panel
    client.post("/api/recording/start", json={"title": "Bosluklu"})
    gaps = seen["recorder"].gaps
    gaps.chunk("Hoparlor", 9, 1, missing=False)
    gaps.chunk("Hoparlor", 12, 2, missing=True)
    gaps.chunk("Hoparlor", 12, 1, missing=False)
    ctrl.check_recording_health()
    assert client.get("/api/night/status").json()["night"]["gaps"] == [
        {"side": "system", "at": 10, "seconds": 2.0}
    ]
    _finish(ctrl)
    (server.recordings_dir / "2026-12-01_10-00-00-eski.wav").write_bytes(b"RIFF0000WAVE" + b"\0" * 5000)
    rows = {r["title"]: r for r in client.get("/api/night/recordings").json()["recordings"]}
    assert rows["Bosluklu"]["gaps"] == 1 and rows["Bosluklu"]["seconds"] == 65
    assert rows["Eski"]["gaps"] is None and rows["Eski"]["seconds"] is None


def test_parse_gap_reads_only_lines_that_name_a_place():
    log = GapLog()
    log.chunk("mic", 1, 1, missing=False)
    log.chunk("mic", 3661, 1, missing=True)
    log.chunk("mic", 3661, 1, missing=False)
    log.late("mic", 2)
    log.halted(5, 1)
    log.dropped("mic", 1)
    assert [parse_gap(x) for x in log.take()] == [
        {"side": "mic", "at": 3660, "seconds": 1.0},
        None,
        {"side": "both", "at": 5, "seconds": 1.0},
        None,
    ]


def test_trace_index_is_the_second_and_a_new_recording_starts_empty(panel, monkeypatch):
    ctrl, server, client, _seen = panel
    server.night.stop()  # the test ticks by hand
    client.post("/api/recording/start", json={"title": "a"})
    minutes = {"v": 3 / 60}
    monkeypatch.setattr(type(ctrl), "recording_elapsed_minutes", property(lambda _s: minutes["v"]))
    server.night.sample()
    live = client.get("/api/night/live?since=0").json()
    assert live["trace"] == [[1.0, 0.0]] * 3 and live["elapsed"] == 3
    minutes["v"] = 5 / 60
    server.night.sample()
    tail = client.get("/api/night/live?since=3").json()
    assert (tail["trace_from"], len(tail["trace"])) == (3, 2)
    assert client.get("/api/night/live?since=900").json()["trace_from"] == 0
    _finish(ctrl)
    assert client.get("/api/night/live").json()["trace"] == []
    client.post("/api/recording/start", json={"title": "b"})
    minutes["v"] = 1 / 60
    server.night.sample()
    assert len(client.get("/api/night/live").json()["trace"]) == 1
    _finish(ctrl)


def test_a_lost_arm_is_reported_until_it_comes_back(panel, monkeypatch):
    ctrl, server, client, seen = panel
    server.night.stop()
    client.post("/api/recording/start", json={})
    monkeypatch.setattr(type(ctrl), "recording_elapsed_minutes", property(lambda _s: 7 / 60))
    seen["recorder"].health_problem = "Kayit kolu dustu (mic: x)"
    server.night.sample()
    assert client.get("/api/night/live").json()["problem"] == {"since": 7, "text": "Kayit kolu dustu (mic: x)"}
    seen["recorder"].health_problem = "Kayit kolu dusup kurtarildi (mic: 1. denemede geri geldi)"
    server.night.sample()
    assert client.get("/api/night/live").json()["problem"] is None
    _finish(ctrl)


def test_a_failed_meeting_can_be_retried_or_dismissed(panel):
    ctrl, _server, client, seen = panel
    seen["fail"] = True
    client.post("/api/recording/start", json={"title": "Kirik"})
    _finish(ctrl)
    error = client.get("/api/night/status").json()["night"]["error"]
    assert error == {"text": "no provider answered", "title": "Kirik", "can_retry": True}
    seen["fail"] = False
    assert client.post("/api/error/retry", json={}).status_code == 200
    deadline = time.monotonic() + 5
    while ctrl.state != PipelineState.IDLE and time.monotonic() < deadline:
        time.sleep(0.02)
    status = client.get("/api/night/status").json()
    assert status["night"]["error"] is None and status["last_report"]
    assert client.post("/api/error/retry", json={}).status_code == 400
    ctrl._fail(RuntimeError("x"), None, "")
    assert client.get("/api/night/status").json()["night"]["error"]["can_retry"] is False
    client.post("/api/error/dismiss", json={})
    assert client.get("/api/night/status").json()["night"]["error"] is None


def test_devices_are_not_listed_while_recording(panel):
    ctrl, server, client, _seen = panel
    calls = []
    server.night._devices_fn = lambda: calls.append(1) or {"microphones": [{"id": "Mic B"}], "monitors": []}
    client.get("/api/night/devices")
    client.post("/api/recording/start", json={})
    assert client.get("/api/night/devices").json()["microphones"] == [{"id": "Mic B"}]
    assert client.post("/api/audio/test", json={}).status_code == 409
    assert client.post("/api/audio/test-output", json={}).status_code == 409
    assert len(calls) == 1
    _finish(ctrl)


class _Calendar:
    def events(self):
        return self

    def list(self, **_kwargs):
        return self

    def execute(self):
        now = datetime.now(timezone.utc)

        def event(name, minutes, **extra):
            start, end = now + timedelta(minutes=minutes), now + timedelta(minutes=minutes + 30)
            return {"id": name, "summary": name, "start": {"dateTime": start.isoformat()},
                    "end": {"dateTime": end.isoformat()}, **extra}

        return {"items": [event("Bitti", -40), event("Toplanti", 30, hangoutLink="https://x"), event("Odak", 90)]}


def _calendar_state(client, wanted):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        got = client.get("/api/night/status").json()["night"]["calendar"]
        if got["state"] == wanted:
            return got
        time.sleep(0.02)
    raise AssertionError(got)


def test_calendar_states(panel):
    ctrl, server, client, _seen = panel
    token = ctrl.cfg.calendar.token_file
    assert _calendar_state(client, "signed_out")["events"] == []
    token.write_text("{}")
    server.night._calendar_service = lambda _p: _Calendar()
    got = _calendar_state(client, "connected")
    assert [(e["title"], e["recordable"]) for e in got["events"]] == [("Toplanti", True), ("Odak", False)]

    def dead(_path):
        raise CalendarSignInNeeded("x")

    server.night._calendar_service = dead
    server.night.forget_calendar()
    _calendar_state(client, "expired")
    ctrl.cfg.general.offline = True
    _calendar_state(client, "offline")


def test_a_dead_token_never_opens_a_browser(tmp_path, monkeypatch):
    pytest.importorskip("google_auth_oauthlib")
    from google_auth_oauthlib.flow import InstalledAppFlow

    from zabit.calendar_watcher import saved_calendar_service

    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", lambda *_a: pytest.fail("sign-in opened"))
    token = tmp_path / "t.json"
    token.write_text("{}")
    with pytest.raises(CalendarSignInNeeded):
        saved_calendar_service(token)


def test_a_sign_in_nobody_answers_gives_the_button_back(tmp_path, monkeypatch):
    pytest.importorskip("google_auth_oauthlib")
    from google_auth_oauthlib.flow import InstalledAppFlow

    from zabit.calendar_watcher import authenticate_google_calendar

    class _Flow:
        def run_local_server(self, *, port, timeout_seconds):
            assert timeout_seconds == 300
            raise AttributeError("timed out")

    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", lambda *_a: _Flow())
    (tmp_path / "c.json").write_text("{}")
    with pytest.raises(RuntimeError, match="Beş dakika"):
        authenticate_google_calendar(tmp_path / "c.json", tmp_path / "t.json")


def test_settings_reach_the_file_and_start_the_calendar_watch(tmp_path, monkeypatch):
    cfg = AppConfig(
        vault=VaultConfig(path=tmp_path, auto_sync=False),
        calendar=CalendarConfig(enabled=False, token_file=tmp_path / "none.json"),
    )
    daemon = MeetingDaemon(cfg, controller=PipelineController(cfg, notifier=_Quiet()))
    monkeypatch.setattr(daemon.watcher, "fetch_upcoming", lambda **_k: pytest.fail("asked without a sign-in"))
    server = WebUIServer(daemon.controller, config_path=tmp_path / "config.toml", daemon=daemon)
    server.apply_config_update({"recorder": {"auto_start_calls": True}, "calendar": {"enabled": True}})
    try:
        assert daemon._poll_thread is not None and daemon._poll_thread.is_alive()
        saved = load_config(tmp_path / "config.toml")
        assert saved.recorder.auto_start_calls and saved.calendar.enabled
    finally:
        daemon.stop()


def test_windows_microphone_test_measures(monkeypatch):
    loud = audio_devices.levels_from_pcm16(array.array("h", [16384, -16384] * 100))
    assert loud["has_signal"] and loud["max_db"] == pytest.approx(-6.0, abs=0.1)
    quiet = audio_devices.levels_from_pcm16(array.array("h", [0] * 100))
    assert not quiet["has_signal"] and quiet["max_db"] == -91.0
    assert audio_devices.levels_from_pcm16(array.array("h"))["level_pct"] == 0


def test_old_records_without_gaps_stay_readable(tmp_path):
    path = tmp_path / datastore.TRANSCRIPTS / "a.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"title": "Eski"}), encoding="utf-8")
    (tmp_path / datastore.RECORDINGS).mkdir()
    record = datastore.meeting_record(tmp_path / datastore.RECORDINGS / "a.wav", tmp_path)
    assert record == {"title": "Eski"}


def test_a_microphone_picked_by_name_opens_through_wasapi():
    from zabit.recorders.windows_wasapi import _pick_device

    class _Pa:
        devices = [
            {"index": 0, "hostApi": 0, "maxInputChannels": 2, "name": "Mic A"},
            {"index": 1, "hostApi": 1, "maxInputChannels": 2, "name": "Mic A"},
            {"index": 2, "hostApi": 2, "maxInputChannels": 1, "name": "Mic A"},
        ]

        def get_device_count(self):
            return len(self.devices)

        def get_device_info_by_index(self, index):
            return self.devices[index]

    assert _pick_device(_Pa(), "mic a", inputs_only=True, host_api=2)["index"] == 2
    assert _pick_device(_Pa(), "mic b", inputs_only=True, host_api=2) is None


def test_disabling_calendar_stops_background_polls(tmp_path, monkeypatch):
    token = tmp_path / "token.json"
    token.write_text("{}")
    cfg = AppConfig(
        vault=VaultConfig(path=tmp_path, auto_sync=False),
        calendar=CalendarConfig(enabled=False, token_file=token),
    )
    daemon = MeetingDaemon(cfg, controller=PipelineController(cfg, notifier=_Quiet()))
    called = []
    monkeypatch.setattr(daemon, "poll_once", lambda: called.append(True) or 0)
    monkeypatch.setattr(daemon._stop_event, "wait", lambda _timeout=None: daemon._stop_event.set())
    daemon._poll_loop()
    assert called == []


def test_background_watcher_never_opens_interactive_sign_in(tmp_path, monkeypatch):
    from zabit import calendar_watcher

    token = tmp_path / "token.json"
    token.write_text("{}")
    cfg = AppConfig(
        vault=VaultConfig(path=tmp_path, auto_sync=False),
        calendar=CalendarConfig(enabled=True, token_file=token),
    )
    daemon = MeetingDaemon(cfg, controller=PipelineController(cfg, notifier=_Quiet()))
    monkeypatch.setattr(
        calendar_watcher,
        "authenticate_google_calendar",
        lambda *_a, **_k: pytest.fail("interactive sign-in opened"),
    )
    monkeypatch.setattr(
        calendar_watcher,
        "saved_calendar_service",
        lambda _p: (_ for _ in ()).throw(CalendarSignInNeeded("expired")),
    )
    with pytest.raises(CalendarSignInNeeded):
        daemon.watcher._get_service()


def _second_ui(tmp_path, monkeypatch, port, *flags):
    """Run `zabit ui` on a port that is already taken; return (exit code, opened urls)."""
    from zabit import cli
    from zabit.config import save_config

    cfg = AppConfig(
        general=GeneralConfig(language="tr", data_dir=str(tmp_path / "data2")),
        vault=VaultConfig(path=tmp_path / "vault", auto_sync=False),
        calendar=CalendarConfig(enabled=False, credentials_file=tmp_path / "c.json", token_file=tmp_path / "t.json"),
    )
    cfg_path = save_config(cfg, tmp_path / "second" / "config.toml")
    opened = []
    monkeypatch.setattr(cli, "open_app_window", lambda url, **_k: opened.append(url) or "test")
    code = cli.main(["--config", str(cfg_path), "ui", "--port", str(port), *flags])
    return code, opened


def test_a_second_ui_shows_the_running_panel_instead_of_dying_unseen(panel, tmp_path, monkeypatch, capsys):
    _ctrl, server, client, _seen = panel
    port = server._httpd.server_address[1]
    assert _second_ui(tmp_path, monkeypatch, port) == (0, [f"http://127.0.0.1:{port}/"])
    assert "zaten çalışıyor" in capsys.readouterr().out
    # The running one is untouched: same instance, its runtime file still there.
    assert client.get("/api/night/status").json()["instance_id"] == server.instance_id
    assert server._runtime_file().exists()
    # Asked not to open a window, it stays the plain refusal it was.
    assert _second_ui(tmp_path, monkeypatch, port, "--no-browser") == (1, [])


def test_a_second_ui_brings_back_the_window_zabit_owns(panel, tmp_path, monkeypatch, capsys):
    from zabit import cli, desktop_app

    _ctrl, server, client, _seen = panel
    port = server._httpd.server_address[1]
    home = server.config_path.parent
    # No window of its own (a daemon, or the browser fallback): nothing to show.
    assert client.post("/api/window/show", json={}).json() == {"shown": False}
    assert desktop_app.show_running_window(home) is False
    shown = []
    server.show_window = lambda: shown.append(1) or True
    assert desktop_app.show_running_window(home) is True and shown == [1]
    # It needs the token like every other change.
    assert httpx.post(f"http://127.0.0.1:{port}/api/window/show", json={}, trust_env=False).status_code == 403
    # The second `zabit ui` finds the running one through its runtime file.
    monkeypatch.setattr(cli, "show_running_window", lambda _dir: desktop_app.show_running_window(home))
    assert _second_ui(tmp_path, monkeypatch, port) == (0, [])
    assert shown == [1, 1] and "öne getirildi" in capsys.readouterr().out


def test_a_second_ui_opens_nothing_when_the_port_belongs_to_another_program(tmp_path, monkeypatch, capsys):
    import socket

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen(1)
        assert _second_ui(tmp_path, monkeypatch, other.getsockname()[1]) == (1, [])
    assert "zaten dinleniyor" in capsys.readouterr().out


def test_the_speaker_test_tells_its_own_tone_from_stale_noise():
    import random

    rate = 48000
    tone = audio_devices.tone_pcm16(rate, 1.0, 1)
    assert audio_devices.tone_share(tone, rate) > 0.9
    rng = random.Random(7)
    noise = array.array("h", [rng.randint(-30000, 30000) for _ in range(rate)])
    assert audio_devices.levels_from_pcm16(noise)["has_signal"] is True
    assert audio_devices.tone_share(noise, rate) < audio_devices.TONE_SHARE_FLOOR / 5
    under_music = array.array("h", [t + n // 6 for t, n in zip(tone, noise)])
    assert audio_devices.tone_share(under_music, rate) > audio_devices.TONE_SHARE_FLOOR
    assert audio_devices.tone_share(array.array("h", [0] * 100), rate) == 0.0
    assert len(audio_devices.tone_pcm16(rate, 0.5, 2)) == rate


def test_a_summarised_recording_shows_its_kinds_and_opens_its_folder(panel, opened_documents):
    ctrl, _server, client, _seen = panel
    ctrl.cfg.general.ask_meeting_type = True
    ctrl._summarize_typed_fn = lambda *_a: SummaryResult(project="inbox", summary_markdown="## Ozet\n- x", provider_used="fake")
    ctrl.start_recording(title="Deneme")
    name = ctrl.active_recording_path.name
    assert ctrl.set_meeting_types(["status", "training"])
    _finish(ctrl)

    row = next(r for r in client.get("/api/night/recordings").json()["recordings"] if r["filename"] == name)
    assert row["types"] == ["status", "training"] and row["has_folder"]
    types = client.get("/api/night/status").json()["night"]["types"]
    assert types["names"]["status"] == "Durum turu ve duyuru" and types["choices"] == []
    assert [k["key"] for k in types["catalog"]][-1] == "none" and types["catalog"][-1]["fixed"]

    opened_documents.clear()
    assert client.post("/api/recordings/open", json={"filename": name}).json()["ok"]
    assert client.post("/api/recordings/open", json={}).json()["ok"]  # the last note written
    assert [p.name for p in opened_documents] == [opened_documents[0].name] * 2
    assert (opened_documents[0] / "durum-turu.md").is_file()

    # A kind made in the panel is offered at once and can be taken back.
    try:
        key = client.post("/api/meeting/catalog", json={"name": "Birebir", "about": "İki kişi.", "sections": [["Konular", "x"]]}).json()["key"]
        assert key == "birebir" and "birebir" in client.get("/api/night/status").json()["night"]["types"]["all"]
        client.post("/api/meeting/catalog/remove", json={"key": key}).json()
        assert "birebir" not in client.get("/api/night/status").json()["night"]["types"]["all"]
    finally:
        meeting_types.load_catalog(None)
