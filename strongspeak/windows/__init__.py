"""Windows backend: list / set / verify the user's default system TTS voice.

Verified against a real Windows 11 VM (2026-12):
- Modern (WinRT/Narrator/"Narrator + Microsoft Text to Speech" apps) use
  HKCU\\Software\\Microsoft\\Speech_OneCore\\Voices  ->  DefaultTokenId (REG_SZ)
  containing the FULL HKLM token path, e.g.
  "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech_OneCore\\Voices\\Tokens\\MSTTS_V110_enUS_ZiraM"
  (registry write + readback verified live).
- Legacy SAPI5 tokens (what Discord/NVDA-style apps enumerate) live in
  HKLM\\SOFTWARE\\Microsoft\\Speech\\Voices\\Tokens (+ Wow6432Node). There is
  no per-user default key for SAPI5 on a clean system; the SAPI5 voice names
  mirror the OneCore ones with a " Desktop" suffix (David/Zira).

So `strongspeak use <voice>` sets DefaultTokenId and verifies by reading it back.
Apps that keep their own in-app voice choice (e.g. Discord's TTS voice
dropdown) still need that pick changed once; the system default they fall
back to is now ours.
"""
import subprocess
import winreg

ONECORE_VOICES = r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens"
SAPI5_VOICES_64 = r"SOFTWARE\Microsoft\Speech\Voices\Tokens"
SAPI5_VOICES_32 = r"SOFTWARE\Wow6432Node\Microsoft\Speech\Voices\Tokens"
USER_PREF_KEY = r"Software\Microsoft\Speech_OneCore\Voices"
PREF_VALUE = "DefaultTokenId"
ONECORE_TOKEN_BASE = "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech_OneCore\\Voices\\Tokens\\"


def _tokens(root, path):
    out = []
    try:
        with winreg.OpenKey(root, path) as k:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                attrs = {"id": name, "name": name, "lang": "?"}
                try:
                    with winreg.OpenKey(k, name + r"\Attributes") as a:
                        attrs["name"] = winreg.QueryValueEx(a, "Name")[0]
                        try:
                            attrs["lang"] = winreg.QueryValueEx(a, "Language")[0]
                        except OSError:
                            pass
                except OSError:
                    pass
                attrs["id"] = name
                out.append(attrs)
    except FileNotFoundError:
        pass
    return out


def list_voices():
    voices = []
    for t in _tokens(winreg.HKEY_LOCAL_MACHINE, ONECORE_VOICES):
        t["api"] = "onecore"
        t["token"] = ONECORE_TOKEN_BASE + t["id"]
        voices.append(t)
    seen = {v["name"] for v in voices}
    for path in (SAPI5_VOICES_64, SAPI5_VOICES_32):
        for t in _tokens(winreg.HKEY_LOCAL_MACHINE, path):
            if t["name"] in seen:
                continue
            seen.add(t["name"])
            t["api"] = "sapi5"
            t["token"] = None  # legacy tokens have no per-user default key
            voices.append(t)
    return voices


def current_default():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_PREF_KEY) as k:
            return winreg.QueryValueEx(k, PREF_VALUE)[0]
    except OSError:
        return None


def set_default(query, speak=True):
    voices = list_voices()
    q = query.lower().strip()
    for suffix in (" desktop", " desktop voice"):
        if q.endswith(suffix):
            q = q[: -len(suffix)]

    def rank(v):
        name = v["name"].lower()
        for suffix in (" desktop", " desktop voice"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
        if q == name or q == v["id"].lower():
            return 0
        if name.startswith(q):
            return 1
        if q in name or q in v["id"].lower():
            return 2
        return 9

    ranked = sorted(
        [v for v in voices if v["api"] == "onecore" and rank(v) < 9], key=rank)
    if not ranked:
        names = ", ".join(v["name"] for v in voices)
        raise SystemExit(f"voice '{query}' not found. Installed: {names}")
    target = ranked[0]
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_PREF_KEY, 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, PREF_VALUE, 0, winreg.REG_SZ, target["token"])
    got = current_default()
    if got != target["token"]:
        raise SystemExit(f"verification failed: registry now says {got!r}")
    print(f"default voice -> {target['name']}  (verified in registry)")
    if speak:
        speak_default()


def speak_default(text="Hello, this is your new system voice."):
    """Speak via System.Speech (SAPI5) — available on every PowerShell 5.1+."""
    ps = ("Add-Type -AssemblyName System.Speech;"
          "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
          f"$s.Speak('{text.replace(chr(39), chr(39)*2)}')")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=90)
