# strongspeak — change your system TTS voice

Cross-platform CLI to make your desktop speak with a voice you actually like.

* **Linux** — replaces the system voice (speech-dispatcher) with local
  [Piper](https://github.com/rhasspy/piper) neural voices. Works everywhere,
  **including Discord on Linux (Vesktop / `--enable-speech-dispatcher`)**,
  which hard-selects the `espeak-ng` module — strongspeak shadows that module
  safely at user level, no root needed. Optional RVC voice-conversion
  add-on turns any Piper voice into any RVC model voice (e.g. Goku).
* **Windows** — lists installed system voices (OneCore + SAPI5) and sets the
  user default voice (the same key Windows Settings writes), verified by
  readback.

## Install

```bash
# needs python3.8+
pipx install .            # or: pip install .  /  python -m strongspeak.cli ...

# or straight from GitHub:
pipx install git+https://github.com/JohnCodeOfficial2019/StrongSpeak.git
```

Linux prerequisites: `speech-dispatcher` and `piper`
(`sudo apt install speech-dispatcher espeak-ng`; piper: `pipx install piper-tts`
or drop your own `piper` binary anywhere on PATH).

## Usage

The short command is **`ssp`** (`strongspeak` is the long form). Bare `ssp` shows status.

```text
ssp v                     # voice catalog (linux) / installed voices (windows)
ssp use ryan              # download + set default voice   (linux)
ssp use amy --file my.onnx --json my.onnx.json   # local model
ssp say "hello world"     # speak through the real system path
ssp c NOISE_W 1.2         # prosody knobs (see below)
ssp                       # status: what's active, what's installed
ssp r                     # undo everything ssp changed (linux)
ssp rvc --pth model.pth   # optional RVC conversion helper (linux)
```

Short forms: `v`=voices, `u`=use, `say`/`t`=test, `c`=config, `r`=restore, `s`=status.

On Windows the same verbs manage system voices:

```powershell
ssp v                     # installed OneCore + SAPI5 voices
ssp use zira              # set user default (verified by readback)
ssp                       # show current default
ssp say "hi"              # speak a test line
```

## How it works on Linux (the hard-won bits)

1. **Generic modules are broken on speechd ≥ 0.12** — the server forces
   "server audio" on modules and ignores their refusal. strongspeak installs a
   stdio shim (`sd_piper`) that fronts `sd_generic` and rewrites the AUDIO
   block to PulseAudio.
2. **Chromium/Discord ignores `DefaultModule`** and hard-codes
   `OUTPUT_MODULE espeak-ng`. strongspeak therefore *shadows the espeak-ng
   module*: a symlink farm of the system module directory where
   `sd_espeak-ng` is strongspeak's shim, served by speechd's `-m` option via a
   **systemd user drop-in** (no root).
3. Voices, energy and EQ are plain `KEY=value` lines in
   `~/.config/strongspeak/config` (hot-reloaded per utterance):
   `VOICE_FILE, BEST_TAKES, COMP, COMP_RATIO, COMP_THR, LUFS,
   NOISE_SCALE, NOISE_W, LENGTH_SCALE, EQ_DB, SPEAKER, PLAYER`.
   `BEST_TAKES=3` + `COMP=on` gives an energetic, uniform delivery
   (picks the liveliest of 3 syntheses, then compresses the range).

Everything lives under `~/.local/share/strongspeak`,
`~/.config/speech-dispatcher` and `~/.config/systemd/user` — and
`strongspeak restore` reverts all of it (original `speechd.conf` is backed up
as `speechd.conf.strongspeak.bak`).

### No systemd?
If your desktop autospawns speech-dispatcher without a systemd user unit,
start the server once with the module farm:
`speech-dispatcher -d -m ~/.local/share/strongspeak/sd-modules`

## Windows notes

`strongspeak use` writes
`HKCU\Software\Microsoft\Speech_OneCore\Voices\DefaultTokenId`
(the key the Settings app itself uses) and reads it back to verify. Apps
with their own voice pickers (e.g. Discord's TTS dropdown) keep their
in-app choice; the *system* default they fall back to is now yours.

## Limitations / roadmap
* Windows: setting the default voice only — installing new voices (Piper as
  a SAPI proxy) is on the roadmap.
* Linux: `strongspeak test` needs `spd-say` or the speechd socket (autospawns).
* Wayland/X11 irrelevant: audio only.

MIT licensed. Models from rhasspy/piper-voices are CC BY (Piper) — check
each voice card.
