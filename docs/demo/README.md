# Try Zabıt on a 90-second meeting

This example uses synthetic voices and a fictional newsletter planning meeting.

1. [Download or play the sample audio](field-notes-meeting.mp3).
2. [Read the actual CPU Whisper transcript](field-notes-transcript.txt) and see the [meeting note](2026-12-08-field-notes-preview-check-in.md).
3. Open the note and [Pending-Tasks.md](Pending-Tasks.md) together in an Obsidian vault. Only Alex's task is queued for review.

The transcript was generated with faster-whisper `small` on CPU. The meeting summary was curated for this demo and written by Zabıt's Markdown exporter. A configured summarizer may phrase it differently.

## Run it on Linux

From the [repository root](../../README.md), with Python 3.11+ and FFmpeg installed:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[cpu]'
demo=$(mktemp -d)
zabit --config "$demo/demo.toml" init --vault "$demo" --self-name Alex --profile cpu-fast
cp docs/demo/field-notes-meeting.mp3 "$demo/"
zabit --config "$demo/demo.toml" process "$demo/field-notes-meeting.mp3" \
  --title 'Field Notes preview check-in' --date 2026-12-08 --attendees Alex,Jordan \
  --language en --backend local --profile cpu-fast --no-dual-channel --no-sync
```

The first run may download the Whisper model. CPU transcription runs locally. The demo config uses Zabıt's normal summarizer defaults. To choose a provider, edit the `[claude]` section in the generated TOML before processing. If all configured providers fail, Zabıt can still write a draft containing the raw transcript. After processing, the CLI prints the path of the generated note. Open the temporary demo folder as an Obsidian vault or read the Markdown with any editor.
