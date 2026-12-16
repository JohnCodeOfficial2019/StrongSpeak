"""Linux backend: speech-dispatcher + Piper (+ optional RVC).

Mechanism (learned the hard way):
- sd_generic modules can't be used on speechd >= 0.12 (forced server audio);
  an sd_piper stdio shim around sd_generic rewrites the AUDIO block to pulse.
- Chromium (Vesktop/Discord Linux) HARD-CODES `OUTPUT_MODULE espeak-ng`,
  so we must shadow the espeak-ng MODULE: a symlink farm of the system module
  dir with sd_espeak-ng replaced by the shim, served via `speech-dispatcher -m`
  installed as a systemd USER drop-in (no root needed).
- Voices come from Piper; playback via pw-play/paplay/aplay; optional RVC
  conversion through a unix-socket daemon.
"""
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from .. import voices as catalog

ASSETS = Path(__file__).parent / "assets"

# ----------------------------------------------------------------- paths
def home() -> Path:
    return Path.home()


def cfg_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", home() / ".config"))


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", home() / ".local/share"))


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", home() / ".local/state"))


def strongspeak_cfg() -> Path:
    return cfg_dir() / "strongspeak" / "config"


def voice_dir() -> Path:
    return data_dir() / "strongspeak" / "voices"


def sd_user_dir() -> Path:
    return cfg_dir() / "speech-dispatcher"


def farm_dir() -> Path:
    return data_dir() / "strongspeak" / "sd-modules"


MARK = "### managed by strongspeak ###"


# ----------------------------------------------------------------- util
def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _systemd_user_unit_exists(unit: str) -> bool:
    r = _run(["systemctl", "--user", "cat", unit])
    return r.returncode == 0


def speechd_running() -> bool:
    r = _run(["pgrep", "-f", "speech-dispatcher"])
    return r.returncode == 0 and bool(r.stdout.strip())


def restart_speechd() -> None:
    if _systemd_user_unit_exists("speech-dispatcher.service"):
        _run(["systemctl", "--user", "restart", "speech-dispatcher.socket",
              "speech-dispatcher.service"])
    else:
        _run(["pkill", "-f", "speech-dispatc[h]er"])  # autospawn respawns it


def _chmod_x(p: Path) -> None:
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ----------------------------------------------------------------- status
def status() -> dict:
    conf = sd_user_dir() / "speechd.conf"
    default_mod = None
    if conf.exists():
        m = re.search(r'^\s*DefaultModule\s+(\S+)', conf.read_text(), re.M)
        default_mod = m.group(1) if m else None
    cur_voice = None
    if strongspeak_cfg().exists():
        m = re.search(r'VOICE_FILE=(\S+)', strongspeak_cfg().read_text())
        cur_voice = m.group(1) if m else None
    return {
        "speechd_installed": shutil.which("speech-dispatcher") is not None,
        "speechd_running": speechd_running(),
        "default_module(user-conf)": default_mod,
        "strongspeak_voice": cur_voice,
        "piper_module_installed": (sd_user_dir() / "modules" / "piper.conf").exists(),
        "espeak_shadow_installed": (sd_user_dir() / "modules" / "espeak-ng.conf").exists(),
        "systemd_dropin": (cfg_dir() / "systemd" / "user" / "speech-dispatcher.service.d"
                           / "strongspeak.conf").exists(),
    }


# ----------------------------------------------------------------- install
def install_assets() -> None:
    """Shim + wrapper + module configs + farm + drop-in. Idempotent."""
    if not shutil.which("speech-dispatcher"):
        sys.exit("speech-dispatcher not found. Install it first (apt install speech-dispatcher / "
                 "pacman -S speech-dispatcher / dnf install speech-dispatcher).")

    # 1. user speechd.conf from system if absent
    sd_user_dir().mkdir(parents=True, exist_ok=True)
    (sd_user_dir() / "modules").mkdir(parents=True, exist_ok=True)
    conf = sd_user_dir() / "speechd.conf"
    if not conf.exists():
        sysconf = Path("/etc/speech-dispatcher/speechd.conf")
        if not sysconf.exists():
            sys.exit("No /etc/speech-dispatcher/speechd.conf found; unsupported setup.")
        shutil.copy(sysconf, conf)

    # 2. shim binaries: sd_piper + farm with sd_espeak-ng/sd_espeak replaced
    libexec = home() / ".local" / "libexec" / "speech-dispatcher-modules"
    libexec.mkdir(parents=True, exist_ok=True)
    shim_dst = libexec / "sd_piper"
    shutil.copy(ASSETS / "sd_shim", shim_dst)
    _chmod_x(shim_dst)

    farm_dir().mkdir(parents=True, exist_ok=True)
    for src_dir in ("/usr/lib/speech-dispatcher-modules",
                    "/usr/lib/x86_64-linux-gnu/speech-dispatcher-modules",
                    "/usr/libexec/speech-dispatcher-modules"):
        d = Path(src_dir)
        if not d.is_dir():
            continue
        for f in d.iterdir():
            link = farm_dir() / f.name
            if f.name in ("sd_espeak-ng", "sd_espeak", "sd_piper"):
                if link.exists() or link.is_symlink():
                    link.unlink()  # don't follow symlinks when replacing
                shutil.copy(shim_dst, farm_dir() / f.name)
                _chmod_x(farm_dir() / f.name)
            else:
                if link.is_symlink() or link.exists():
                    link.unlink()
                link.symlink_to(f)

    # 3. playback wrapper
    bin_dir = home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    wrapper = bin_dir / "strongspeak-play"
    shutil.copy(ASSETS / "strongspeak-play", wrapper)
    _chmod_x(wrapper)

    # 4. module configs (both the default-module path AND the espeak-ng shadow)
    add_voices = "\n".join([
        'AddVoice        "EN"    "NONE"          "strongspeak-voice"',
        'AddVoice        "EN-US" "NONE"          "strongspeak-voice"',
        'AddVoice        "EN-GB" "NONE"          "strongspeak-voice"',
        'AddVoice        "EN-US" "NONE"          "English (America)"',
        'AddVoice        "EN-US" "MALE1"         "strongspeak-voice"',
        'AddVoice        "EN-US" "FEMALE1"       "strongspeak-voice"',
        'AddVoice        "EN"    "MALE1"         "strongspeak-voice"',
        'AddVoice        "EN"    "FEMALE1"       "strongspeak-voice"',
    ])
    mod = f"""{MARK}
GenericExecuteSynth "{wrapper} '$DATA'"
GenericDefaultCharset "UTF-8"
{add_voices}
DefaultVoice    "strongspeak-voice"
"""
    (sd_user_dir() / "modules" / "piper.conf").write_text(mod)
    (sd_user_dir() / "modules" / "espeak-ng.conf").write_text(mod)

    # 5. DefaultModule piper (back up original first)
    text = conf.read_text()
    bak = conf.with_suffix(".conf.strongspeak.bak")
    if not bak.exists():
        shutil.copy(conf, bak)
    text = re.sub(r'^\s*DefaultModule\s+.*$', '', text, flags=re.M)
    text += f"\n{MARK}\nDefaultModule piper\n"
    conf.write_text(text)

    # 6. systemd user drop-in so the socket-activated server uses our farm
    if _systemd_user_unit_exists("speech-dispatcher.service"):
        dropin_dir = cfg_dir() / "systemd" / "user" / "speech-dispatcher.service.d"
        dropin_dir.mkdir(parents=True, exist_ok=True)
        (dropin_dir / "strongspeak.conf").write_text(
            f"{MARK}\n[Service]\nExecStart=\n"
            f"ExecStart=/usr/bin/speech-dispatcher -s -t 0 -m {farm_dir()}\n")
        _run(["systemctl", "--user", "daemon-reload"])
        note = ""
    else:
        note = ("NOTE: no systemd user unit for speech-dispatcher found. If your "
                "desktop autospawns speechd WITHOUT -m, the espeak-ng shadow won't "
                "apply to Chromium clients; see README 'No systemd'.")
        print(note)

    # 7. strongspeak config file
    strongspeak_cfg().parent.mkdir(parents=True, exist_ok=True)
    if not strongspeak_cfg().exists():
        strongspeak_cfg().write_text(f"{MARK}\n# VOICE_FILE is set by `strongspeak use`\n")


def set_config_key(key: str, value: str) -> None:
    p = strongspeak_cfg()
    lines = p.read_text().splitlines() if p.exists() else [MARK]
    out, found = [], False
    for ln in lines:
        if ln.strip().startswith(key + "="):
            out.append(f"{key}={value}")
            found = True
        else:
            out.append(ln)
    if not found:
        out.append(f"{key}={value}")
    p.write_text("\n".join(out) + "\n")


# ----------------------------------------------------------------- download
def download_voice(name: str, url: str = None, json_url: str = None,
                   local_file: str = None, local_json: str = None) -> Path:
    import urllib.request
    voice_dir().mkdir(parents=True, exist_ok=True)
    onnx = voice_dir() / f"{name}.onnx"
    js = voice_dir() / f"{name}.onnx.json"
    if local_file:
        shutil.copy(local_file, onnx)
        if local_json:
            shutil.copy(local_json, js)
        elif onnx.with_suffix("").with_suffix(".onnx.json").exists():
            pass
        return onnx
    u = url or catalog.onnx_url(name)
    j = json_url or (url + ".json" if url else catalog.json_url(name))
    for src, dst in ((u, onnx), (j, js)):
        if dst.exists() and dst.stat().st_size > 1024:
            continue
        print(f"downloading {src}")
        tmp = dst.with_suffix(dst.suffix + ".part")
        with urllib.request.urlopen(src, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        tmp.rename(dst)
    return onnx


def use_voice(name: str, url=None, json_url=None, file=None, json_file=None) -> None:
    install_assets()
    print(f"installing voice '{name}' ...")
    onnx = download_voice(name, url, json_url, file, json_file)
    set_config_key("VOICE_FILE", str(onnx))
    if name in [k for k, v in catalog.VOICES.items() if v[1]]:
        print(catalog.MULTI_NOTE)
    restart_speechd()
    print(f"done. Test:  strongspeak test  (or: spd-say 'Hello, I am {name} now')")


def restore() -> None:
    conf = sd_user_dir() / "speechd.conf"
    bak = conf.with_suffix(".conf.strongspeak.bak")
    if bak.exists():
        shutil.copy(bak, conf)
        print("restored speechd.conf")
    for m in ("piper.conf", "espeak-ng.conf"):
        f = sd_user_dir() / "modules" / m
        if f.exists():
            f.unlink()
    d = cfg_dir() / "systemd" / "user" / "speech-dispatcher.service.d" / "strongspeak.conf"
    if d.exists():
        d.unlink()
        _run(["systemctl", "--user", "daemon-reload"])
    wrapper = Path.home() / ".local" / "bin" / "strongspeak-play"
    if wrapper.exists() and "strongspeak" in wrapper.read_text(errors="ignore")[:600]:
        wrapper.unlink()
        print("removed strongspeak-play wrapper")
    restart_speechd()
    print("speech-dispatcher restored to defaults.")


# ----------------------------------------------------------------- test
def test_speak(text: str = "Hello, your system voice is working.") -> int:
    if shutil.which("spd-say"):
        r = _run(["spd-say", text])
        print(f"spd-say rc={r.returncode} {r.stderr.strip()}")
        return r.returncode
    # raw protocol fallback (libspeechd uses CRLF)
    import socket
    sock = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())) / \
        "speech-dispatcher" / "speechd.sock"
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    s.connect(str(sock))
    s.sendall(f"INIT strongspeak 1.0\r\nSET SELF CLIENT_NAME \"strongspeak\"\r\nspeak\r\nDATA {text}\r\n.\r\n".encode())
    print(s.recv(4096).decode(errors="replace"))
    s.close()
    return 0
