import argparse
import os
import sys


def main(argv=None):
    prog = os.path.basename(sys.argv[0] or "ssp")
    ap = argparse.ArgumentParser(
        prog=prog,
        description="Change your system TTS voice. Linux: Piper via speech-dispatcher "
                    "(works with Discord/Vesktop). Windows: manage default SAPI5/OneCore voices.")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("status", aliases=["s"], help="show current configuration")
    sub.add_parser("voices", aliases=["v", "list"], help="list voices (linux: catalog, windows: installed)")
    p = sub.add_parser("use", aliases=["u", "set"], help="set the default voice")
    p.add_argument("voice", help="catalog name (see `ssp v`), or Windows voice name")
    p.add_argument("--url", help="custom .onnx url (linux)")
    p.add_argument("--json-url", help="custom .onnx.json url (linux)")
    p.add_argument("--file", help="local .onnx file (linux)")
    p.add_argument("--json", dest="json_file", help="local .onnx.json file (linux)")
    sub.add_parser("restore", aliases=["r"], help="(linux) revert speech-dispatcher to defaults")
    p = sub.add_parser("test", aliases=["say", "t"], help="speak a test utterance")
    p.add_argument("text", nargs="?", default="Hello, your system voice is working.")
    p = sub.add_parser("config", aliases=["c"], help="(linux) set a config knob, e.g. c NOISE_W 1.2")
    p.add_argument("key")
    p.add_argument("value")
    p = sub.add_parser("rvc", help="(linux) show optional RVC voice-conversion setup")
    p.add_argument("--pth", help="RVC .pth model to wire up")

    args = ap.parse_args(argv)
    if args.cmd is None:
        args.cmd = "status"
    # argparse stores the alias the user typed; normalize to primary name
    args.cmd = {"s": "status", "v": "voices", "list": "voices",
                "u": "use", "set": "use", "r": "restore",
                "say": "test", "t": "test", "c": "config"}.get(args.cmd, args.cmd)
    if args.cmd == "use" or args.cmd == "set":
        args.cmd = "use"

    if sys.platform.startswith("linux"):
        from . import linux as be
        if args.cmd == "status":
            for k, v in be.status().items():
                print(f"{k:28} {v}")
        elif args.cmd == "voices":
            from . import voices as cat
            for name, (label, _multi, _path) in cat.VOICES.items():
                print(f"{name:12} {label}")
            print("\ncustom: ssp use <name> --url https://.../voice.onnx --json-url ...json")
        elif args.cmd == "use":
            be.use_voice(args.voice, args.url, args.json_url, args.file, args.json_file)
        elif args.cmd == "restore":
            be.restore()
        elif args.cmd == "test":
            sys.exit(be.test_speak(args.text))
        elif args.cmd == "config":
            be.install_assets()
            be.set_config_key(args.key, args.value)
            print(f"{args.key}={args.value} -> {be.strongspeak_cfg()}")
        elif args.cmd == "rvc":
            be.install_assets()
            from .rvc import guide
            guide(pth=args.pth)
        elif args.cmd == "list":
            print("on Linux the active voice is in: strongspeak status")
        else:
            ap.error("unknown command")
    elif sys.platform == "win32":
        from . import windows as be
        if args.cmd in ("list", "voices"):
            for v in be.list_voices():
                print(f"{v['api']:8} [{v['lang']}] {v['name']}")
        elif args.cmd in ("use", "set"):
            be.set_default(args.voice)
        elif args.cmd == "status":
            print(f"onecore_default: {be.current_default()}")
        elif args.cmd == "test":
            be.speak_default(args.text)
        else:
            ap.error(f"'{args.cmd}' is not needed on Windows")
    else:
        sys.exit(f"unsupported platform: {sys.platform}")


if __name__ == "__main__":
    main()
