"""HuggingFace voice-model discovery for the `ssp ui` search.

Community Piper voices live in arbitrary HF repos; we search model ids for
"piper" and then look at each repo's file tree for *.onnx + matching
*.onnx.json pairs (the Piper format strongspeak installs).
"""
import json
import urllib.parse
import urllib.request

API = "https://huggingface.co/api"
UA = {"User-Agent": "strongspeak"}


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


LANG_PATTERNS = {
    "english": r"(^|[-_/])(en[-_]?[-_]|eng[-_/])(?!\w)|en_US|en_GB",
    "japanese": r"(^|[-_/])(ja[-_]|jp[-_])|japanese|[\u3040-\u30ff]",
    "chinese": r"(^|[-_/])(zh[-_]|cn[-_])|chinese|[\u4e00-\u9fff]",
    "german": r"(^|[-_/])(de[-_]|german)",
    "french": r"(^|[-_/])(fr[-_]|french)",
    "spanish": r"(^|[-_/])(es[-_]|es_ES|spanish)",
    "italian": r"(^|[-_/])(it[-_]|italian)",
    "portuguese": r"(^|[-_/])(pt[-_]|br[-_]|portuguese|brazil)",
    "russian": r"(^|[-_/])(ru[-_]|russian)",
    "korean": r"(^|[-_/])(ko[-_]|korean)|[\uAC00-\uD7AF]",
    "polish": r"(^|[-_/])(pl[-_]|polish|polski)",
    "turkish": r"(^|[-_/])(tr[-_]|turkish)",
    "dutch": r"(^|[-_/])(nl[-_]|dutch)",
    "arabic": r"(^|[-_/])(ar[-_]|arabic)",
    "hindi": r"(^|[-_/])(hi[-_]|hindi)",
}


def _langs_of(entry):
    import re
    text = entry["id"].lower() + " " + " ".join(entry.get("tags") or []).lower()
    found = [lang for lang, pat in LANG_PATTERNS.items()
             if re.search(pat, text)]
    return found


_HUB = {"ts": 0.0, "entries": [], "refreshing": False}


def _hub(cache_dir=None, force=False):
    """Full list of piper-model repos on HF.

    HF's search API is single-token only (multi-word queries return zero),
    so we pull the clean single-word result sets once and filter locally.
    If cache_dir is given, persists across runs and refreshes in the
    background (stale-while-revalidate) so searches are always instant.
    """
    import threading
    import time
    from pathlib import Path
    now = time.time()
    fresh = now - _HUB["ts"] < 600 and _HUB["entries"]
    if fresh and not force:
        return _HUB["entries"]

    # cold process: try disk cache first
    disk = Path(cache_dir) / "hub.json" if cache_dir else None
    if not _HUB["entries"] and disk and disk.exists():
        try:
            data = json.loads(disk.read_text())
            if isinstance(data, dict) and data.get("entries"):
                _HUB.update(ts=data.get("ts", 0), entries=data["entries"])
                # stale-by-age but served instantly; refresh off-thread
                if not _HUB["refreshing"]:
                    _HUB["refreshing"] = True
                    threading.Thread(target=_refresh_hub, args=(disk,),
                                     daemon=True).start()
                return _HUB["entries"]
        except Exception:
            pass

    out = _refresh_hub(disk)
    return out if out else _HUB["entries"]


def _refresh_hub(disk=None):
    import time
    seen, out = set(), []
    for token in ("piper", "vits-piper", "piper-tts", "piper-voices"):
        try:
            models = _get(f"{API}/models?search={token}&limit=1000&full=false")
        except Exception:
            models = []
        for m in models:
            mid = m.get("id", "")
            if "/" not in mid or mid in seen:
                continue
            seen.add(mid)
            e = {"id": mid,
                 "likes": m.get("likes", 0) or 0,
                 "downloads": m.get("downloads", 0) or 0}
            e["langs"] = _langs_of(e)
            out.append(e)
    _HUB["refreshing"] = False
    if out:
        _HUB["ts"] = time.time()
        _HUB["entries"] = out
        if disk:
            try:
                disk.parent.mkdir(parents=True, exist_ok=True)
                tmp = disk.with_suffix(".tmp")
                tmp.write_text(json.dumps({"ts": _HUB["ts"], "entries": out}))
                tmp.replace(disk)
            except Exception:
                pass
    return out


def search(query="", limit=30, lang="", sort="best", cache_dir=None):
    """Filter the cached piper hub locally. Returns [{id, likes, downloads, langs}]."""
    entries = _hub(cache_dir)
    toks = [t for t in (query or "").lower().split() if t]
    out = [e for e in entries
           if all(t in e["id"].lower() or t in " ".join(e["langs"]) for t in toks)]
    if lang:
        out = [e for e in out if lang in e["langs"]]
    if sort == "likes":
        out.sort(key=lambda x: -x["likes"])
    elif sort == "downloads":
        out.sort(key=lambda x: -x["downloads"])
    else:
        out.sort(key=lambda x: (-(x["likes"] or 0), -(x["downloads"] or 0)))
    return out[:limit]


def voices_in_repo(repo):
    """List (name, onnx_path, json_path) voice pairs found in an HF repo."""
    try:
        tree = _get(f"{API}/models/{urllib.parse.quote(repo)}/tree/main?recursive=true")
    except Exception:
        try:  # some repos use master
            tree = _get(f"{API}/models/{urllib.parse.quote(repo)}/tree/master?recursive=true")
        except Exception:
            return []
    if not isinstance(tree, list):
        return []
    files = {f["path"]: f for f in tree if f.get("type") == "file"}
    onnx = [p for p in files if p.endswith(".onnx")]
    out = []
    for p in onnx:
        base = p[:-len(".onnx")]
        d = p.rsplit("/", 1)[0] + "/" if "/" in p else ""
        cand = [p + ".json", base + ".json", d + "config.json", "config.json"]
        j = next((c for c in cand if c in files), None)
        if j:
            out.append({"name": base.rsplit("/", 1)[-1], "path": p, "json": j,
                        "size": files[p].get("size", 0)})
    return out[:100]


def download_url(repo, path):
    return f"https://huggingface.co/{repo}/resolve/main/{urllib.parse.quote(path)}"


def resolve(value):
    """Resolve a user-supplied string to (onnx_url, json_url) or None.

    Accepts: direct .onnx URL, 'hf:<repo>[/<pathprefix>]', plain '<repo>' or
    '<repo>/<path>' if it looks like an HF model id.
    """
    if value.startswith("http") and value.split("?")[0].endswith(".onnx"):
        return value, value + ".json"
    v = value[3:] if value.startswith("hf:") else value
    if "/" not in v or v.startswith("http"):
        return None
    repo = v
    prefix = ""
    if len(v.split("/")) > 2:  # repo/sub/path
        parts = v.split("/")
        repo = "/".join(parts[:2])
        prefix = "/".join(parts[2:])
    hits = voices_in_repo(repo)
    if prefix:
        hits = [h for h in hits if h["path"] == prefix or h["path"].startswith(prefix + "/")]
    if not hits:
        return None
    h = hits[0]
    return download_url(repo, h["path"]), download_url(repo, h["json"])


def pair_for(repo, path):
    """(onnx_url, json_url, name) for a specific file inside a repo."""
    for h_ in voices_in_repo(repo):
        if h_["path"] == path:
            return download_url(repo, h_["path"]), download_url(repo, h_["json"]), h_["name"]
    return None
