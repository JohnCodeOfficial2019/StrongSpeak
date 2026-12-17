"""Desktop app mode: launches the StrongSpeak Electron shell (see electron/).

The shell (electron/main.js) spawns `ssp ui` as a local server and shows it in
a real window. `ssp app` just finds and starts it:

1. $STRONGSPEAK_ELECTRON           — directory with main.js/package.json (dev)
2. `strongspeak-app` on PATH       — installed AppImage/binary (packaged)
3. <repo>/electron                 — only when running from a source checkout

If none exist, prints where to get it and falls back to the browser UI.
"""
import os
import shutil
import subprocess
import sys


def _find_shell():
    d = os.environ.get("STRONGSPEAK_ELECTRON")
    if d and os.path.isfile(os.path.join(d, "main.js")):
        return d
    exe = shutil.which("strongspeak-app")
    if exe:
        return exe
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cand = os.path.join(repo, "electron")
    if os.path.isfile(os.path.join(cand, "main.js")) and os.path.isdir(
            os.path.join(cand, "node_modules")):
        return cand
    return None


NOT_FOUND = """StrongSpeak desktop needs the Electron shell (one-time):
    cd <repo>/electron && npm install        # dev: then re-run `ssp app`
or install the packaged AppImage as `strongspeak-app` on your PATH.
Falling back to the browser UI.
"""


def run(port=8765, lan=False):
    shell = _find_shell()
    if shell is None:
        print(NOT_FOUND)
        from .ui import serve
        serve(port=port, open_browser=True, lan=lan)
        return
    env = dict(os.environ, STRONGSPEAK_PORT=str(port))
    if os.path.isdir(shell):
        npx = shutil.which("npx") or shutil.which("npm")
        if not npx:
            print("The desktop shell needs Node.js (npx) on PATH.\n")
            from .ui import serve
            serve(port=port, open_browser=True, lan=lan)
            return
        cmd = [npx, "electron", ".", "--no-sandbox"]
    else:
        cmd = [shell]
    try:
        sys.exit(subprocess.call(cmd, cwd=shell if os.path.isdir(shell) else None, env=env))
    except KeyboardInterrupt:
        pass
