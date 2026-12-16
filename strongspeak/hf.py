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


def search(query="", limit=30):
    """Search HF for piper-style voice repos. Returns [{id, likes, downloads}].

    Tries the query verbatim first, then query+"piper"; returns [] when
    neither matches (no silent fallback to a generic popular list).
    """
    queries = [query.strip()] if query.strip() else ["piper"]
    if "piper" not in queries[0].lower():
        queries.append(queries[0] + " piper")
    out = []
    for q in queries:
        try:
            models = _get(f"{API}/models?search={urllib.parse.quote(q)}&limit={limit * 2}&full=false")
        except Exception:
            models = []
        out = []
        for m in models:
            mid = m.get("id", "")
            if "/" not in mid:
                continue
            out.append({
                "id": mid,
                "likes": m.get("likes", 0) or 0,
                "downloads": m.get("downloads", 0) or 0,
            })
        if out:
            break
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
