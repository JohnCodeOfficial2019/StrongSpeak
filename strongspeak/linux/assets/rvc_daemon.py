#!/usr/bin/env python3
"""Goku RVC conversion daemon.

Listens on a unix socket ($XDG_RUNTIME_DIR/goku-rvc.sock). Each connection sends
one JSON line: {"in": "/path/in.wav", "out": "/path/out.wav"}.
The daemon converts and replies "OK" or "ERR <msg>", then closes the connection.

Modes:
  (default)   run daemon loop
  --once IN OUT   one-shot conversion, no socket (cold fallback used by the wrapper)
"""
import json
import os
import socket
import sys
import threading

BASE = os.path.join(os.environ.get("XDG_DATA_HOME",
               os.path.expanduser("~/.local/share")), "strongspeak", "rvc")
SOCK_PATH = os.environ.get("STRONGSPEAK_RVC_SOCKET", os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "strongspeak-rvc.sock"))


def _merge(conf, path):
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    conf[k.strip()] = v.strip()
    except FileNotFoundError:
        pass


def load_conf():
    conf = {"PITCH": "2", "INDEX_RATE": "0.4", "F0_METHOD": "rmvpe",
            "VOICE": "", "MODELS_DIR": os.path.join(BASE, "models"),
            "RMS_MIX": "1.15", "PROTECT": "0.25"}
    # legacy per-daemon conf first, then the shared `ssp config` file wins
    _merge(conf, os.path.join(BASE, "rvc.conf"))
    _merge(conf, os.path.join(BASE, "goku.conf"))
    _merge(conf, os.path.join(os.environ.get("XDG_CONFIG_HOME",
            os.path.expanduser("~/.config")), "strongspeak", "config"))
    return conf


def build_engine(conf):
    # torch >=2.6 defaults weights_only=True; fairseq/rmvpe checkpoints are legacy pickles
    import torch
    _orig_load = torch.load
    torch.load = lambda *a, **k: _orig_load(*a, **{**k, "weights_only": False})

    from rvc_python.infer import RVCInference
    if not conf["VOICE"]:
        # no `ssp config VOICE x` yet -> first model in the folder wins
        mods = sorted(m for m in os.listdir(conf["MODELS_DIR"])
                      if os.path.isdir(os.path.join(conf["MODELS_DIR"], m))) if os.path.isdir(conf["MODELS_DIR"]) else []
        if not mods:
            raise SystemExit("no models in " + conf["MODELS_DIR"] +
                             " - train one:  ssp train MyVoice <clips/>")
        conf["VOICE"] = mods[0]
    eng = RVCInference(models_dir=conf["MODELS_DIR"], device="cpu")
    eng.load_model(conf["VOICE"])
    eng.set_params(
        f0up_key=int(conf["PITCH"]),
        f0method=conf["F0_METHOD"],
        index_rate=float(conf["INDEX_RATE"]),
        rms_mix_rate=float(conf["RMS_MIX"]),
        protect=float(conf["PROTECT"]),
    )
    return eng


def main():
    conf = load_conf()
    if "--once" in sys.argv:
        i = sys.argv.index("--once")
        inp, outp = sys.argv[i + 1], sys.argv[i + 2]
        eng = build_engine(conf)
        eng.infer_file(inp, outp)
        return

    eng = build_engine(conf)
    eng_voice = [conf["VOICE"]]
    lock = threading.Lock()

    try:
        os.unlink(SOCK_PATH)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK_PATH)
    os.chmod(SOCK_PATH, 0o600)
    srv.listen(8)
    print(f"goku-rvc daemon ready on {SOCK_PATH} (voice={conf['VOICE']} pitch={conf['PITCH']})", flush=True)

    while True:
        conn, _ = srv.accept()
        def handle(conn=conn):
            with conn:
                try:
                    req = json.loads(conn.recv(65536).decode())
                    conf_now = load_conf()  # hot-reapply tuning knobs
                    with lock:
                        if conf_now["VOICE"] and conf_now["VOICE"] != eng_voice[0] \
                                and os.path.exists(os.path.join(conf_now["MODELS_DIR"], conf_now["VOICE"])):
                            eng.load_model(conf_now["VOICE"])  # hot-swap trained voice
                            eng_voice[0] = conf_now["VOICE"]
                    eng.set_params(
                        f0up_key=int(conf_now["PITCH"]),
                        f0method=conf_now["F0_METHOD"],
                        index_rate=float(conf_now["INDEX_RATE"]),
                        rms_mix_rate=float(conf_now["RMS_MIX"]),
                        protect=float(conf_now["PROTECT"]),
                    )
                    with lock:  # single CPU engine: serialize conversions
                        eng.infer_file(req["in"], req["out"])
                    conn.sendall(b"OK")
                except Exception as e:  # noqa: BLE001
                    conn.sendall(f"ERR {e}".encode()[:2000])
        threading.Thread(target=handle, daemon=True).start()


if __name__ == "__main__":
    main()
