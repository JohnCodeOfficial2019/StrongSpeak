"""Curated Piper voice catalog (rhasspy/piper-voices on Hugging Face).

All paths verified against the HF file tree (2026-12). Anything not listed:
`strongspeak use <name> --url <onnx-url> [--json-url <url>]` or
`strongspeak use <name> --file voice.onnx --json voice.onnx.json`
"""

BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

# name: (label, path-without-.onnx, multi_speaker)
VOICES = {
    # English (US)
    "ryan":       ("American male, energetic", False, "en/en_US/ryan/medium/en_US-ryan-medium"),
    "ryan-hi":    ("American male, energetic, high quality", False, "en/en_US/ryan/high/en_US-ryan-high"),
    "lessac":     ("American neutral, calm", False, "en/en_US/lessac/medium/en_US-lessac-medium"),
    "lessac-hi":  ("American neutral, high quality", False, "en/en_US/lessac/high/en_US-lessac-high"),
    "amy":        ("American female", False, "en/en_US/amy/medium/en_US-amy-medium"),
    "ljspeech":   ("American female (LJSpeech)", False, "en/en_US/ljspeech/high/en_US-ljspeech-high"),
    "joe":        ("American male (deep)", False, "en/en_US/joe/medium/en_US-joe-medium"),
    "libritts-r": ("American multi-speaker (39 voices)", True, "en/en_US/libritts_r/medium/en_US-libritts_r-medium"),
    # English (GB)
    "cori":       ("British female", False, "en/en_GB/cori/high/en_GB-cori-high"),
    "alan":       ("British male (Australian)", False, "en/en_GB/alan/medium/en_GB-alan-medium"),
    "alba":       ("British (Scottish) female", False, "en/en_GB/alba/medium/en_GB-alba-medium"),
    # Other languages
    "thorsten":   ("German male", False, "de/de_DE/thorsten/high/de_DE-thorsten-high"),
    "kerstin":    ("German female", False, "de/de_DE/kerstin/medium/de_DE-kerstin-medium"),
    "siwis":      ("French female", False, "fr/fr_FR/siwis/medium/fr_FR-siwis-medium"),
    "upmc":       ("French female (medical)", False, "fr/fr_FR/upmc/medium/fr_FR-upmc-medium"),
    "sharvard":   ("Spanish (Spain)", False, "es/es_ES/sharvard/medium/es_ES-sharvard-medium"),
    "claude-mx":  ("Spanish (Mexican) male", False, "es/es_MX/claude/high/es_MX-claude-high"),
    "daniela":    ("Spanish (Argentine) female", False, "es/es_AR/daniela/high/es_AR-daniela-high"),
    "serena":     ("Italian female", False, "it/it_IT/serena/high/it_IT-serena-high"),
    "paola":      ("Italian female", False, "it/it_IT/paola/medium/it_IT-paola-medium"),
    "irina":      ("Russian female", False, "ru/ru_RU/irina/medium/ru_RU-irina-medium"),
    "ruslan":     ("Russian male", False, "ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium"),
    "faber":      ("Portuguese (Brazilian) male", False, "pt/pt_BR/faber/medium/pt_BR-faber-medium"),
    "alex-nl":    ("Dutch male", False, "nl/nl_NL/alex/medium/nl_NL-alex-medium"),
    "nathalie":   ("Dutch (Belgian) female", False, "nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium"),
    "huayan":     ("Chinese female", False, "zh/zh_CN/huayan/medium/zh_CN-huayan-medium"),
    "chaowen":    ("Chinese male", False, "zh/zh_CN/chaowen/medium/zh_CN-chaowen-medium"),
    "alma":       ("Swedish female", False, "sv/sv_SE/alma/medium/sv_SE-alma-medium"),
    "dfki-tr":    ("Turkish", False, "tr/tr_TR/dfki/medium/tr_TR-dfki-medium"),
    "lada":       ("Ukrainian female", False, "uk/uk_UA/lada/medium/uk_UA-lada-medium"),
    "lili":       ("Slovak female", False, "sk/sk_SK/lili/medium/sk_SK-lili-medium"),
}

MULTI_NOTE = "multi-speaker voice: add SPEAKER=<n> to ~/.config/strongspeak/config"


def onnx_url(name):
    return f"{BASE}/{VOICES[name][2]}.onnx"


def json_url(name):
    return f"{BASE}/{VOICES[name][2]}.onnx.json"


def label(name):
    return VOICES[name][0]
