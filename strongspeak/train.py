"""`ssp train` — dataset prep + finish wizard for training your own RVC voice.

Everything your CPU can usefully do (validate, clean, slice silence-aware,
zip) happens locally; the GPU part is one click into Applio's official
Google Colab. `--finish` slots the downloaded model into StrongSpeak.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

COLAB = "https://colab.research.google.com/github/IAHispano/Applio/blob/main/assets/Applio_NoUI.ipynb"
MIN_GOOD_MIN = 10.0
SLICE_MAX = 12.0
SLICE_MIN_KEEP = 1.5
SILENCE_DB = "-45dB"


def _have_ffmpeg():
    return shutil.which("ffmpeg") and shutil.which("ffprobe")


def _dur(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def _gather(inputs):
    exts = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".mp4", ".mkv", ".webm", ".aac"}
    files = []
    for p in inputs:
        p = Path(p).expanduser()
        if p.is_dir():
            files += [f for f in sorted(p.rglob("*")) if f.suffix.lower() in exts]
        elif p.exists():
            files.append(p)
        else:
            print(f"  ! skipping (not found): {p}")
    return files


def _silence_spans(path):
    """Non-silent (start,end) spans from ffmpeg silencedetect."""
    r = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af",
         f"silencedetect=noise={SILENCE_DB}:d=0.4", "-f", "null", "-"],
        capture_output=True, text=True)
    log = r.stderr
    starts = [float(m) for m in re.findall(r"silence_start:\s*([\d.]+)", log)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([\d.]+)", log)]
    total = _dur(path)
    spans, pos = [], 0.0
    for s, e in zip(starts, ends):
        if s > pos:
            spans.append((pos, s))
        pos = e
    if pos < total:
        spans.append((pos, total))
    return spans


def _split_span(s, e):
    """Long spans get split so clips stay SLICE_MAX seconds."""
    out = []
    while e - s > SLICE_MAX * 1.25:
        cut = s + (e - s) / 2
        # nudge toward the middle third; good enough without content analysis
        out.append((s, cut))
        s = cut
    out.append((s, e))
    return out


def _prepare(files, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    made, skipped = 0, 0
    for i, f in enumerate(files):
        print(f"  [{i+1}/{len(files)}] {f.name}", flush=True)
        spans = _silence_spans(f)
        for s, e in spans:
            for cs, ce in _split_span(s, e):
                dur = ce - cs
                if dur < SLICE_MIN_KEEP:
                    skipped += 1
                    continue
                made += 1
                name = out_dir / f"clip{made:04d}.wav"
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-ss", f"{cs:.3f}",
                     "-t", f"{dur:.3f}", "-i", str(f),
                     "-ac", "1", "-ar", "16000",
                     "-af", "loudnorm=I=-18:TP=-2",
                     str(name)], check=True)
    return made, skipped


def data_base():
    import os
    return Path(os.environ.get("XDG_DATA_HOME",
               Path.home() / ".local" / "share")) / "strongspeak"


def start(name, inputs):
    if not _have_ffmpeg():
        sys.exit("needs ffmpeg:  sudo apt install ffmpeg")
    if not inputs:
        sys.exit("usage: ssp train MyVoice <folder-or-audio-files...>")
    files = _gather(inputs)
    total = sum(_dur(f) for f in files)
    print(f"\ninput: {len(files)} files, {total/60:.1f} minutes total")
    if total < 300:
        print("  ⚠ under 5 minutes of audio — models will sound slurred. "
              "Aim for 10–60 min of the character speaking.")
    elif total < MIN_GOOD_MIN * 60:
        print(f"  ok — more is better though ({MIN_GOOD_MIN:.0f}+ min is the sweet spot).")
    base = data_base() / "train" / name
    ds = base / "dataset"
    if ds.exists():
        shutil.rmtree(ds)
    print("cleaning + slicing (silence-aware, mono 16k):")
    made, skipped = _prepare(files, ds)
    if not made:
        sys.exit("no usable speech spans found — are the files real audio?")
    minutes = sum(_dur(c) for c in ds.glob("*.wav")) / 60
    zip_path = base / f"{name}_dataset"
    shutil.make_archive(str(zip_path), "zip", ds)
    (base / "info.json").write_text(json.dumps(
        {"name": name, "clips": made, "minutes": round(minutes, 1)}))

    print(f"""
✅ dataset ready: {made} clean clips ({minutes:.1f} min of speech)
   zip to upload: {zip_path}.zip

NEXT (about one hour, free, no PC GPU needed):
  1. Open Applio's official Colab notebook in your browser:
     {COLAB}
     (you'll be asked to connect Google Drive — models save there)
  2. Run the cells top to bottom until the TRAIN section.
  3. Upload {zip_path}.zip to Google Drive, unzip it anywhere, and set
     dataset_path to that folder. Set model name to: {name}
  4. Keep the defaults (RVC v2 · RMVPE · batch 8 · ~800 epochs ·
     save-only-latest), then Start Training and let it run (~30–60 min).
  5. When done, download the two files it produces:
        {name}.pth   and   {name}.index
  6. Come back and run:
        ssp train --finish {name} {name}.pth {name}.index
""")


def finish(name, paths):
    base = data_base() / "rvc"
    dest = base / "models" / name
    dest.mkdir(parents=True, exist_ok=True)
    got_pth = False
    for p in paths:
        p = Path(p).expanduser()
        if not p.exists():
            print(f"  ! not found: {p}")
            continue
        if p.suffix == ".pth":
            shutil.copy(p, dest / f"{name}.pth")
            got_pth = True
        elif p.suffix == ".index":
            shutil.copy(p, dest / f"{name}.index")
        elif p.is_dir():  # Applio zips sometimes hold a folder
            for f in p.rglob("*"):
                if f.suffix == ".pth":
                    shutil.copy(f, dest / f"{name}.pth")
                    got_pth = True
                elif f.suffix == ".index":
                    shutil.copy(f, dest / f"{name}.index")
    if not got_pth:
        sys.exit("no .pth file found in the paths you gave")
    print(f"✅ model installed: {dest}")
    print(f"""
last steps (once):
  1. one-time RVC server setup:   ssp rvc
  2. tell the server the voice:   ssp config VOICE {name}
  3. test it:                     ssp say "HEY! THIS IS MY NEW VOICE!"
  4. tune pitch/attitude live:    ssp ui   (🎚️ Tuning tab)
hint: PITCH is semitones from your Piper base voice — start 0 for male
characters, try -3..-5 for female, +2..+4 for deep/big characters.""")
