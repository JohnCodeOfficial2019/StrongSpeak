import argparse
import os
import sys


def main(argv=None):
    prog = os.path.basename(sys.argv[0] or "ssp")
    ap = argparse.ArgumentParser(
        prog=prog,
        description="Change your system TTS voice. Linux: Piper via speech-dispatcher "
                    "(works with Discord/Vesktop). Windows: manage default SAPI5/OneCore voices.")
    ap.add_argument("-V", "--version", action="version",
                    version="strongspeak " + __import__("importlib.metadata",
                        fromlist=["version"]).version("strongspeak"))
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("status", aliases=["s"], help="show current configuration")
    sub.add_parser("voices", aliases=["v", "list"], help="list voices (linux: catalog, windows: installed)")
    p = sub.add_parser("use", aliases=["u", "set", "add"], help="set the default voice (catalog name, URL, or huggingface.co repo)")
    p.add_argument("voice", help="catalog name (see `ssp v`), https://...voice.onnx, or HF 'repo[/path]'")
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
    p = sub.add_parser("train", help="prep clips for training your own RVC voice / --finish a trained model")
    p.add_argument("name", help="voice name (no spaces)")
    p.add_argument("inputs", nargs="*", help="folder or audio files of the character speaking")
    p.add_argument("--finish", action="store_true",
                   help="install trained .pth/.index from Colab and wire it up")
    p = sub.add_parser("ui", aliases=["web"], help="open the voice browser UI in your browser")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--lan", action="store_true",
                   help="bind to LAN so sandboxed browsers (snap Firefox) can reach it")
    p = sub.add_parser("app", help="native desktop window (needs: pipx inject strongspeak PySide6-Essentials PySide6-Addons)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--lan", action="store_true", help="bind LAN too (rarely useful for the window)")

    args = ap.parse_args(argv)
    if args.cmd is None:
        args.cmd = "status"
    # argparse stores the alias the user typed; normalize to primary name
    args.cmd = {"s": "status", "v": "voices", "list": "voices",
                "u": "use", "set": "use", "r": "restore", "add": "use",
                "say": "test", "t": "test", "c": "config",
                "web": "ui", "fin": "train"}.get(args.cmd, args.cmd)
    if args.cmd == "use" or args.cmd == "set":
        args.cmd = "use"

    if args.cmd == "train":
        from . import train as tr
        if args.finish:
            tr.finish(args.name, args.inputs)
        else:
            tr.start(args.name, args.inputs)
        return
    if args.cmd == "ui":
        from .ui import serve
        serve(port=args.port, open_browser=not args.no_browser, lan=args.lan)
        return
    if args.cmd == "app":
        from .app import run
        run(port=args.port, lan=args.lan)
        return

    if sys.platform.startswith("linux"):
        from . import linux as be
        if args.cmd == "status":
            for k, v in be.status().items():
                print(f"{k:28} {v}")
        elif args.cmd == "voices":
            from . import voices as cat
            for name, (label, _multi, _path) in cat.VOICES.items():
                print(f"{name:12} {label}")
            print("\ncustom: ssp add <name|https://.../voice.onnx|huggingface-repo>")
        elif args.cmd == "use":
            url, jurl = args.url, args.json_url
            from .voices import VOICES as _cat
            v = args.voice
            if not url and not args.file and v not in _cat:
                # smart resolve: direct .onnx URL or HuggingFace repo
                from . import hf as _hf
                if v.startswith("http"):
                    url = v
                    jurl = jurl or (v.split("?")[0] + ".json")
                else:
                    print(f"not in catalog - searching HuggingFace for '{v}' ...")
                    pair = _hf.resolve(v)
                    if not pair:
                        sys.exit(f"'{v}' not in catalog and no piper voice found on HuggingFace.\n"
                                 f"Try `ssp ui` to browse, or pass --url/--file.")
                    url, jurl = pair
                    print(f"found: {url}")
            be.use_voice(v.rsplit("/", 1)[-1].replace(".onnx", "") or "custom",
                         url, jurl, args.file, args.json_file)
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
