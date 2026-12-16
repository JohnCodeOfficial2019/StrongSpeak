"""Optional RVC voice-conversion add-on (Linux).

ttsctl plays Piper audio directly unless ~/.config/ttsctl/config has
RVC_SOCKET=<path> and a conversion daemon is listening. Setting it up needs a
Python <=3.10 env with torch (CPU) + rvc-python, because models are heavy:

  uv venv --python 3.10 ~/.local/share/ttsctl/rvc/venv     (or python3.10 -m venv)
  ~/.local/share/ttsctl/rvc/venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
  ~/.local/share/ttsctl/rvc/venv/bin/pip install torchaudio rvc-python
  # if fairseq build fails with 'No such file: c++', install a compiler:
  #   sudo apt install build-essential   (or a zig cc shim on PATH)

Place model files at ~/.local/share/ttsctl/rvc/models/<Voice>/<Voice>.pth
(and optional <Voice>.index)  -- rvc-python requires the per-model subdir.

Then run the bundled daemon (assets/rvc_daemon.py) under your init system:
  <venv>/bin/python ~/.local/share/ttsctl/rvc/rvc_daemon.py   # listens on
  # $XDG_RUNTIME_DIR/ttsctl-rvc.sock; tune with ~/.local/share/ttsctl/rvc/rvc.conf
  ttsctl config RVC_SOCKET $XDG_RUNTIME_DIR/ttsctl-rvc.sock

A ready-made systemd user unit:
  ~/.config/systemd/user/ttsctl-rvc.service
    [Unit] Description=ttsctl RVC daemon
    [Service] ExecStart=<venv python> ~/.local/share/ttsctl/rvc/rvc_daemon.py
              Restart=on-failure Nice=5
    [Install] WantedBy=default.target
"""
from pathlib import Path


def guide(pth=None):
    base = Path.home() / ".local" / "share" / "ttsctl" / "rvc"
    print(__doc__)
    if pth:
        import shutil
        voice = Path(pth).stem
        dest = base / "models" / voice
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy(pth, dest / f"{voice}.pth")
        idx = Path(pth).with_suffix(".index")
        if idx.exists():
            shutil.copy(idx, dest / f"{voice}.index")
        print(f"\nmodel installed: {voice} -> {dest}")
        print(f"next:  ttsctl config RVC_SOCKET $XDG_RUNTIME_DIR/ttsctl-rvc.sock")
