"""Local web UI: `ssp ui`. Serves a single-page app on http://127.0.0.1:<port>
(or 0.0.0.0 with --lan for sandboxed browsers like snap Firefox).

Features: built-in catalog, HuggingFace voice search, in-browser preview
(synthesizes a sample with local piper, nothing installed), one-click install,
prosody sliders, test-through-system-speech, restore. Linux-first; on Windows
the UI lists OneCore/SAPI5 voices and sets the default.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import hf

PORT = 8765
SAMPLE = "Hey! This is how I sound. Pretty cool, right?"


def _piper_bin():
    p = shutil.which("piper")
    if p:
        return p
    for c in (os.path.expanduser("~/.local/bin/piper"),
              os.path.expanduser("~/.local/pipx/venvs/piper-tts/bin/piper")):
        if os.path.isfile(c):
            return c
    return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # ---------------------------------------------------------- helpers
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n).decode() or "{}")

    def _cache_dir(self):
        from . import linux as be
        d = be.data_dir() / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _be(self):
        if sys.platform.startswith("linux"):
            from . import linux as be
        else:
            from . import windows as be
        return be

    # ---------------------------------------------------------- routes
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == "/":
                self._send(200, PAGE, "text/html; charset=utf-8")
            elif u.path == "/api/state":
                self._send(200, self._state())
            elif u.path == "/api/search":
                try:
                    cd = self._cache_dir()
                except Exception:
                    cd = None
                self._send(200, hf.search(q.get("q", [""])[0], lang=q.get("lang", [""])[0],
                                          sort=q.get("sort", ["best"])[0], cache_dir=cd))
            elif u.path == "/api/repo":
                self._send(200, hf.voices_in_repo(q.get("repo", [""])[0]))
            else:
                self._send(404, {"error": "not found"})
        except Exception as e:  # keep server alive, report to UI
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            b = self._body()
            be = self._be()
            if u.path == "/api/install":
                self._send(200, self._install(b, be))
            elif u.path == "/api/preview":
                self._send(200, self._preview(b), "audio/wav")
            elif u.path == "/api/say":
                text = b.get("text") or SAMPLE
                if hasattr(be, "test_speak"):
                    rc = be.test_speak(text)
                else:
                    be.speak_default(text)
                    rc = 0
                self._send(200, {"rc": rc})
            elif u.path == "/api/config":
                be.install_assets()
                be.set_config_key(b["key"], str(b["value"]))
                self._send(200, {"ok": True})
            elif u.path == "/api/win/set":
                be.set_default(b["name"], speak=False)
                self._send(200, self._state())
            elif u.path == "/api/restore":
                be.restore()
                self._send(200, self._state())
            else:
                self._send(404, {"error": "not found"})
        except SystemExit as e:  # backend validation errors
            self._send(400, {"error": str(e)})
        except Exception as e:
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    # ---------------------------------------------------------- impl
    def _state(self):
        from .voices import VOICES
        st = {"platform": sys.platform, "piper": bool(_piper_bin()),
              "catalog": [{"name": n, "label": v[0]} for n, v in VOICES.items()]}
        be = self._be()
        if sys.platform.startswith("linux"):
            st["status"] = {k: str(v) for k, v in be.status().items()}
            try:
                cfg = be.strongspeak_cfg()
                st["config"] = dict(
                    ln.split("=", 1) for ln in cfg.read_text().splitlines()
                    if "=" in ln) if cfg.exists() else {}
            except Exception:
                st["config"] = {}
        else:
            st["win_voices"] = be.list_voices()
            st["win_default"] = str(be.current_default())
        return st

    @staticmethod
    def _cache_paths(murl):
        """Same naming _preview uses, so a previewed model installs from cache."""
        slug = abs(hash(murl)) % 10**8
        name = murl.rsplit("/", 1)[-1]
        from . import linux as be
        cache = be.data_dir() / "cache"
        return cache / f"{slug}-{name}", cache / f"{slug}-{name}.json"

    def _install(self, b, be):
        kind = b.get("kind")
        if not sys.platform.startswith("linux"):
            return self._win_set(b, be)
        if kind == "catalog":
            from .voices import onnx_url as _ou
            murl = _ou(b["name"])
            onnx, jpath = self._cache_paths(murl)
            if onnx.exists() and jpath.exists():
                be.use_voice(b["name"], file=str(onnx), json_file=str(jpath))
            else:
                be.use_voice(b["name"])
        else:
            if kind == "url":
                murl, jurl = b["url"], b["json_url"]
            elif kind == "hf":
                pair = (hf.pair_for(b["repo"], b["path"]) if b.get("path")
                        else hf.resolve(b["repo"]))
                if not pair:
                    raise SystemExit(f"no piper voice found in {b['repo']}")
                murl, jurl = pair[0], pair[1]
            else:
                raise SystemExit("bad install request")
            name = b.get("name", "custom")
            onnx, jpath = self._cache_paths(murl)
            if onnx.exists() and jpath.exists():
                # already downloaded by preview -> install instantly
                be.use_voice(name, file=str(onnx), json_file=str(jpath))
            else:
                be.use_voice(name, url=murl, json_url=jurl)
        return self._state()

    def _win_set(self, b, be):
        name = b.get("win_name") or b.get("name") or "zira"
        be.set_default(name, speak=False)
        return self._state()

    def _preview(self, b):
        """Download (cached) + synthesize SAMPLE locally; return wav bytes."""
        if not sys.platform.startswith("linux"):
            raise SystemExit("preview uses local piper; Windows: use the system voice test")
        pb = _piper_bin()
        if not pb:
            raise SystemExit("piper binary not found - install: pipx install piper-tts")
        from . import linux as be
        from .voices import onnx_url, json_url
        cache = be.data_dir() / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        if b.get("kind") == "catalog":
            murl, jurl = onnx_url(b["name"]), json_url(b["name"])
        elif b.get("kind") == "hf":
            pair = (hf.pair_for(b["repo"], b["path"]) if b.get("path")
                    else hf.resolve(b["repo"]))
            if not pair:
                raise SystemExit("no piper voice found")
            murl, jurl = pair[0], pair[1]
        elif b.get("kind") == "url":
            murl, jurl = b["url"], b["json_url"]
        else:
            raise SystemExit("bad preview request")
        onnx, _jp = self._cache_paths(murl)
        if not onnx.exists():
            for url, dest in ((murl, onnx), (jurl, cache / (onnx.name + ".json"))):
                tmp = tempfile.NamedTemporaryFile(dir=cache, delete=False)
                with urllib.request.urlopen(
                        urllib.request.Request(url, headers={"User-Agent": "strongspeak"}),
                        timeout=300) as r, open(tmp.name, "wb") as f:
                    shutil.copyfileobj(r, f)
                os.replace(tmp.name, dest)
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "p.wav")
            subprocess.run([pb, "--model", str(onnx), "--output_file", out],
                           input=SAMPLE.encode(), stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=120, check=True)
            return open(out, "rb").read()


def _lan_ip():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def serve(port=PORT, open_browser=True, lan=False):
    host = "0.0.0.0" if lan else "127.0.0.1"
    shown = _lan_ip() if lan else "127.0.0.1"
    if shown is None:
        shown = "127.0.0.1"
    url = f"http://{shown}:{port}"
    print(f"StrongSpeak UI: {url}   (Ctrl+C to stop)")
    if lan:
        print("  ^ reachable from other devices on your network; anyone on it can")
        print("    change this machine's voice settings. Stop with Ctrl+C when done.")
    else:
        print("  (browser can't load it? snap Firefox & hardened browsers block")
        print("   localhost — run:  ssp ui --lan   and open the printed LAN URL)")
    srv = ThreadingHTTPServer((host, port), Handler)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>StrongSpeak — voice studio</title><style>
:root{--bg:#0b0d12;--card:#151923;--card2:#1b2030;--line:#232a3b;
--tx:#eef1f8;--dim:#a9b2c4;--acc:#7c6cff;--acc2:#4ecdc4;--warn:#ffb454;--bad:#ff6b81;
--grad:linear-gradient(135deg,#7c6cff,#4ecdc4)}
*{box-sizing:border-box}button{font-family:inherit}
input{font-family:inherit}
body{margin:0;font:14.5px/1.55 'Segoe UI',system-ui,sans-serif;color:var(--tx);min-height:100vh;
background:radial-gradient(1200px 500px at 80% -10%,rgba(124,108,255,.14),transparent),
radial-gradient(900px 400px at -10% 0%,rgba(78,205,196,.10),transparent),var(--bg)}
header{display:flex;gap:14px;align-items:center;padding:16px 26px;position:sticky;top:0;z-index:5;
background:rgba(11,13,18,.82);backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
.logo{width:38px;height:38px;border-radius:12px;background:var(--grad);display:grid;place-items:center;
font-size:19px;box-shadow:0 4px 18px rgba(124,108,255,.45)}
h1{font-size:17px;margin:0;letter-spacing:.3px}
h1 small{display:block;color:var(--dim);font-size:11.5px;font-weight:400;margin-top:-3px}
#cur{margin-left:auto;text-align:right;font-size:12.5px;color:var(--dim)}
#cur b{color:var(--tx)}
main{max-width:980px;margin:26px auto 80px;padding:0 18px}
.tabs{display:flex;gap:6px;margin-bottom:18px;background:var(--card);border:1px solid var(--line);
padding:5px;border-radius:14px;width:max-content;max-width:100%;overflow:auto}
.tabs button{background:transparent;border:0;color:var(--dim);padding:8px 18px;border-radius:10px;
cursor:pointer;font-size:13.5px;font-weight:600;white-space:nowrap;display:inline-flex;align-items:center;gap:6px;line-height:1}
.tabs button.on{background:var(--card2);color:var(--tx);box-shadow:0 2px 10px rgba(0,0,0,.35)}
.search{position:relative;margin-bottom:12px}
.search input{width:100%;padding:13px 16px 13px 44px;border-radius:14px;border:1px solid var(--line);
background:var(--card);color:var(--tx);font-size:15px;outline:none;transition:border .15s}
.search input:focus{border-color:var(--acc)}
.search input::placeholder{color:#7e8798}
.search svg{position:absolute;left:14px;top:13px;opacity:.5}
.head-l{color:var(--dim);font-size:13px;margin:4px 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;
display:flex;flex-direction:column;gap:10px;transition:transform .12s,border .15s;position:relative}
.card:hover{transform:translateY(-2px);border-color:#37415c}
.card .nm{font-weight:700;font-size:15px;word-break:break-word}
.card .lb{color:var(--dim);font-size:12.5px;min-height:18px}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.chip{font-size:10.5px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;padding:3px 9px;
border-radius:99px;background:var(--card2);color:var(--dim);border:1px solid var(--line)}
.chip.q{color:#4ecdc4;border-color:#1f4d49}
.chip.sz{color:#b39cff;border-color:#3a3166}
.acts{display:flex;gap:8px;margin-top:2px}
.btn{flex:1;display:flex;align-items:center;justify-content:center;gap:7px;padding:9px 12px;
border-radius:11px;border:1px solid var(--line);background:var(--card2);color:var(--tx);
cursor:pointer;font-weight:600;font-size:13px;transition:.15s}
.btn:hover{border-color:var(--acc)}
.btn.pri{background:var(--grad);color:#0b1020;border:0}
.btn.pri:hover{filter:brightness(1.12)}
.btn:disabled{opacity:.55;cursor:wait}
.spin{width:13px;height:13px;border:2px solid rgba(11,16,32,.3);border-top-color:#0b1020;
border-radius:50%;animation:sp .7s linear infinite;display:none}
.btn.busy .spin{display:inline-block}
@keyframes sp{to{transform:rotate(360deg)}}
.card.playing{border-color:var(--acc2)}
.badge-cur{position:absolute;top:12px;right:12px;font-size:10px;font-weight:800;color:#0b1020;
background:var(--grad);padding:3px 8px;border-radius:99px;letter-spacing:.5px}
#toasts{position:fixed;bottom:20px;left:50%;transform:translateX(-50%);display:flex;
flex-direction:column;gap:8px;z-index:20;width:min(480px,92vw)}
.toast{background:var(--card2);border:1px solid var(--line);border-left:4px solid var(--acc2);
padding:11px 15px;border-radius:12px;box-shadow:0 8px 30px rgba(0,0,0,.5);font-size:13.5px;
animation:pop .18s ease}
.toast.err{border-left-color:var(--bad)}
.toast.wait{border-left-color:var(--warn)}
@keyframes pop{from{transform:translateY(8px);opacity:0}}
.knobs{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.knob{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.knob label{display:flex;justify-content:space-between;font-size:12px;color:var(--dim);font-weight:700}
.knob output{color:var(--acc2);font-weight:800}
.knob input[type=range]{width:100%;accent-color:var(--acc);margin-top:6px}
.knob .hint{font-size:11px;color:#6b7488;margin-top:2px}
.filters{display:flex;gap:8px;align-items:center;margin-bottom:12px;flex-wrap:wrap}
.filters select{background:var(--card);border:1px solid var(--line);color:var(--tx);
border-radius:10px;padding:8px 12px;font-size:13px;outline:none;cursor:pointer}
.filters select:focus{border-color:var(--acc)}
.steps{display:grid;gap:10px}
.step{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;font-size:13.5px;color:var(--dim)}
.step b{color:var(--tx)}
.step.warn{border-color:#4d3a1f}
.empty{text-align:center;color:var(--dim);padding:50px 0;font-size:14px}
.empty .big{font-size:36px;margin-bottom:8px}
.footbar{display:flex;gap:10px;margin-top:22px;flex-wrap:wrap}
</style></head><body>
<header><div class=logo>🗣</div><h1>StrongSpeak<small>system voice studio</small></h1>
<span id=cur></span></header>
<main>
<div class=tabs>
<button id=t-cat class=on onclick="tab('cat')">✨ Built-in voices</button>
<button id=t-srch onclick="tab('srch')">🔎 Community voices</button>
<button id=t-knb onclick="tab('knb')">🎚️ Tuning</button>
<button id=t-trn onclick="tab('trn')">🎭 Train a voice</button></div>
<div id=p-cat>
<div class=search>
<svg width=16 height=16 viewBox="0 0 24 24" fill=none stroke=#98a1b3 stroke-width=2><circle cx="11" cy="11" r="7"/><<path d="m21 21 -4.3 -4.3"/></svg>
<input id=cq placeholder="Filter the built-in Piper catalog…" oninput=catList()></div>
<div class=head-l id=catCount></div>
<div class=grid id=cat></div>
<div class=empty id=catEmpty style=display:none><div class=big>🎙</div>nothing matches that filter</div></div>
<div id=p-srch style=display:none>
<div class=search>
<svg width=16 height=16 viewBox="0 0 24 24" fill=none stroke=#98a1b3 stroke-width=2><circle cx="11" cy="11" r="7"/><<path d="m21 21 -4.3 -4.3"/></svg>
<input id=sq placeholder="Search HuggingFace… try: japanese, german male, robot, anime…"
 onkeydown="if(event.key==='Enter')doSearch()" oninput="clearTimeout(window._sdt);window._sdt=setTimeout(()=>{if(document.getElementById('sq').value.trim())doSearch()},500)"></div>
<div class=filters>
<select id=flang><option value="">Any language</option></select>
<select id=fsort><option value=best>Sort: best</option><option value=likes>Sort: most liked</option><option value=downloads>Sort: most downloaded</option></select>
<span class=head-l style=margin:0>Community Piper voices on huggingface.co — preview before you install.</span></div>
<div id=hits></div></div>
<div id=p-trn style=display:none>
<div class=head-l style=font-size:15px;color:var(--tx);font-weight:700>Want a character voice that nobody has uploaded yet? You can train one — here is the whole recipe.</div>
<div class=steps>
<div class=step><b>0 · Check first 🤞</b><br>Search the <a href=# onclick="tab('srch');document.getElementById('sq').focus();return false" style=color:var(--acc2)>Community voices</a> tab and huggingface.co for “&lt;your character&gt; RVC” — famous characters (Goku, Trump, GLaDOS, …) usually already have trained models. Skip to step 4 if you find one.</div>
<div class=step><b>1 · Collect audio 🎧</b><br>You need <b>10–60 minutes of clean speech</b> by the character: anime episodes, game dialogue, audiobooks, interviews. Only their voice — avoid songs, crowd noise, long music beds. More clean audio beats more total audio.</div>
<div class=step style="border-color:var(--acc)"><b>1.5 · Let StrongSpeak prep your clips ⚡</b><br>Put the audio files in a folder and run <code style="background:var(--card2);padding:2px 6px;border-radius:6px">ssp train MyVoice ~/clips/</code> — it validates length, cleans, silence-slices into perfect clips and zips them for the Colab. After training: <code style="background:var(--card2);padding:2px 6px;border-radius:6px">ssp train --finish MyVoice MyVoice.pth MyVoice.index</code> installs &amp; wires the model.</div>
<div class=step><b>2 · Clean it 🧹</b><br>Strip background music/noise with <b>UVR5</b> (free, works on CPU) — search “Ultimate Vocal Remover”. Cut silences; slice into 5–30s clips. Applio (next step) does the slicing for you.</div>
<div class=step><b>3 · Train with Applio 🏋️</b><br>Use <a href=https://github.com/IAHispano/Applio target=_blank style=color:var(--acc2)>Applio</a> — the beginner-friendly RVC trainer. Training needs an NVIDIA GPU, but their <b>free Google Colab notebook</b> handles that: upload your clips to the dataset folder, click Train (~30–60 min), audition it against a test clip, export <b>model.pth</b> (+ .index file).</div>
<div class=step><b>4 · Plug it into StrongSpeak 🔌</b><br>Run <code style="background:var(--card2);padding:2px 6px;border-radius:6px">ssp rvc --pth yourmodel.pth</code> — it prints the exact steps to install the conversion server. Your PC’s CPU converts speech in ~1s per message (training is the only part that needs a GPU).</div>
<div class=step><b>5 · Dial it in 🎛</b><br>The base Piper voice stays underneath — pick one close to the character’s pitch (deep male → ryan/joe, female → amy, Japanese → an Japanese base), then use the <b>PITCH</b> slider: a deep female character from a male base ≈ −3 to −5, a tall male ≈ +1 to +4. NOISE_W is attitude. Test → adjust → done.</div>
<div class=step warn><b>⚖️ Be decent ⚖️</b><br>Keep character/celebrity voice models for personal & fan projects. Don’t impersonate real people to deceive, scam, or put words in their mouths — and some voice actors are actively having takedown requests sent, so keep it private if you’re unsure.</div>
</div></div>
<div id=p-knb style=display:none>
<div class=knobs id=knobs></div>
<div class=footbar>
<button class="btn pri" style=max-width:300px onclick="sayTest()">🔊 Test through my system voice</button>
<button class=btn style=max-width:170px onclick="doRestore()">↩ Undo all</button></div>
<p class=head-l>Changes apply instantly (hot-reloaded) — pick a voice anywhere, then test it right here.</p></div>
</main>
<div id=toasts></div>
<script>
let S=null,playing=null;const audio=new Audio();
audio.onplay=()=>{if(playing)playing.classList.add('playing')};
audio.onpause=audio.onended=()=>{if(playing)playing.classList.remove('playing')};
function toast(m,cls,ms=3500){const t=document.createElement('div');t.className='toast '+(cls||'');
 t.textContent=m;document.getElementById('toasts').appendChild(t);
 if(ms)setTimeout(()=>t.remove(),ms);return t}
async function j(u,o){const r=await fetch(u,o);const c=r.headers.get('content-type')||'';
 if(!r.ok)throw new Error(c.includes('json')?(await r.json()).error:'HTTP '+r.status);
 return c.includes('json')?r.json():r.blob()}
async function refresh(){S=await j('/api/state');const cur=document.getElementById('cur');
 if(S.platform==='win32'){cur.innerHTML='default: <b>'+((S.win_default||'').split('_').slice(-1)[0]||'?')+'</b>'}
 else{const v=S.status.strongspeak_voice;cur.innerHTML=(v&&v!=='None')
 ?'current voice<br><b>'+(v.split('/').pop().replace('.onnx',''))+'</b>':'no voice set yet'}
 catList();if(S.platform==='win32')winCards()}
function tab(t){for(const p of['cat','srch','knb','trn']){
 document.getElementById('p-'+p).style.display=p===t?'block':'none';
 document.getElementById('t-'+p).className=p===t?'on':''}
 if(t==='knb')knobForm()}
function card(name,label,chips,actions){const d=document.createElement('div');d.className='card';
 d.innerHTML='<div class=nm></div><div class=lb></div><div class=chips></div><div class=acts></div>';
 d.querySelector('.nm').textContent=name;d.querySelector('.lb').textContent=label||'';
 const ch=d.querySelector('.chips');for(const[c,cls]of(chips||[])){const x=document.createElement('span');
  x.className='chip '+(cls||'');x.textContent=c;ch.appendChild(x)}
 const a=d.querySelector('.acts');for(const[icon,txt,cls,fn]of actions){const b=document.createElement('button');
  b.className='btn '+(cls||'');b.innerHTML='<span class=spin></span><span>'+icon+' '+txt+'</span>';
  b.onclick=()=>fn(b,d);a.appendChild(b)}return d}
function chipsFor(label){const c=[];const l=(label||'').toLowerCase();
 if(l.includes('high'))c.push(['high quality','q']);
 const w=l.split(' ')[0];if(w)c.push([w,'']);return c}
function curVoice(){return S.platform==='win32'
 ?((S.win_default||'').split('_').slice(-1)[0]||'').toLowerCase()
 :(S.status.strongspeak_voice||'').split('/').pop().replace('.onnx','').toLowerCase()}
function catList(){if(!S)return;const f=(document.getElementById('cq').value||'').toLowerCase();
 const cur=curVoice();const c=document.getElementById('cat');c.innerHTML='';
 const hit=S.catalog.filter(v=>(v.name+' '+v.label).toLowerCase().includes(f));
 document.getElementById('catCount').textContent=hit.length+' voices';
 document.getElementById('catEmpty').style.display=hit.length?'none':'block';
 for(const v of hit){const d=card(v.name,v.label,chipsFor(v.label),
  [['▶','Listen','',()=>preview({kind:'catalog',name:v.name},v.name)],
   ['⬇','Set as voice','pri',()=>install({kind:'catalog',name:v.name},v.name)]]);
  if(cur&&(v.name.toLowerCase()===cur||cur.includes(v.name.toLowerCase()))){
   const b=document.createElement('span');b.className='badge-cur';b.textContent='ACTIVE';d.appendChild(b)}
  c.appendChild(d)}}
function winCards(){const c=document.getElementById('cat');c.innerHTML='';
 document.getElementById('catCount').textContent=S.win_voices.length+' installed voices';
 const cur=curVoice();
 for(const v of S.win_voices){const d=card(v.name,'',[[String(v.api||'').toUpperCase(),''],[(v.lang||''),'']],
  [['✓','Set as default','pri',async(b)=>{b.classList.add('busy');try{
    await j('/api/win/set',{method:'POST',body:JSON.stringify({name:v.name})});
    toast('✅ '+v.name+' is your system voice');refresh()}
   catch(e){toast(e.message,'err')}finally{b.classList.remove('busy')}}]]);
  if(cur&&v.name.toLowerCase().includes(cur)){const bb=document.createElement('span');
   bb.className='badge-cur';bb.textContent='ACTIVE';d.appendChild(bb)}
  c.appendChild(d)}}
const LANGS=['english','japanese','chinese','german','french','spanish','italian','portuguese','russian','korean','polish','turkish','dutch','arabic','hindi'];
(function(){const s=document.getElementById('flang');
 for(const l of LANGS){const o=document.createElement('option');o.value=l;o.textContent=l;
  o.textContent=l[0].toUpperCase()+l.slice(1);s.appendChild(o)}
 s.onchange=doSearch;document.getElementById('fsort').onchange=doSearch})();
async function doSearch(){const q=document.getElementById('sq').value.trim();
 const lang=document.getElementById('flang').value,sort=document.getElementById('fsort').value;
 const t=toast('🔎 searching huggingface.co…','wait',0);
 try{const all=await j('/api/search?q='+encodeURIComponent(q)+'&sort='+sort);
  const h=lang?all.filter(r=>(r.langs||[]).includes(lang)):all;
  const e=document.getElementById('hits');
  if(!h.length){e.innerHTML='<div class=empty><div class=big>🤷</div>'+
   (lang&&all.length?'none of the '+all.length+' results look like '+lang+' — try “Any language”'
   :'no piper voices matched <b>'+q+'</b> — try a language, accent or name<br><span style=font-size:12.5px>character voices (Goku, GLaDOS, Trump…) are usually <b>RVC</b> models, not piper — check the 🎭 Train a voice tab</span>')+'</div>';t.remove();return}
  e.innerHTML='<div class=head-l>'+h.length+' voice repos found'+(lang&&h.length<all.length?' (filtered from '+all.length+')':'')+'</div>';
  const g=document.createElement('div');g.className='grid';e.appendChild(g);
  for(const r of h)g.appendChild(card(r.id.split('/').slice(-1)[0],r.id,
   [[(r.langs&&r.langs[0])||'any lang','q'],['♥ '+r.likes,''],['⬇ '+r.downloads,'']],
   [['📂','Browse voices','',()=>browse(r.id)]]));
 }catch(err){toast('search failed: '+err.message,'err');
  document.getElementById('hits').innerHTML='<div class=empty><div class=big>⚠️</div>search failed: '+err.message+'</div>'}finally{t.remove()}}
async function browse(id){const t=toast('📂 listing '+id,'wait',0);
 try{const v=await j('/api/repo?repo='+encodeURIComponent(id));
  const key='box-'+id.replace(/\W/g,'_');let box=document.getElementById(key);
  if(!box){box=document.createElement('div');box.id=key;
   box.innerHTML='<div class=head-l>'+id+'</div>';
   const g=document.createElement('div');g.className='grid';box.appendChild(g);
   document.getElementById('hits').appendChild(box);box.scrollIntoView({behavior:'smooth'})}
  const g=box.querySelector('.grid');g.innerHTML='';
  if(!v.length){t.remove();toast('no .onnx piper voices in '+id,'err');return}
  for(const x of v)g.appendChild(card(x.name,id,[[(x.size/1e6).toFixed(0)+' MB','sz']],
   [['▶','Listen','',()=>preview({kind:'hf',repo:id,path:x.path},x.name)],
    ['⬇','Set as voice','pri',()=>install({kind:'hf',repo:id,path:x.path,name:x.name},x.name)]]));
  t.remove()}catch(err){t.remove();toast(err.message,'err')}}
async function preview(b,label){if(S.platform!=='linux'){toast('preview uses local piper (linux only)','err');return}
 const t=toast('🎧 synthesizing "'+label+'"… first download can take a moment','wait',0);
 try{const blob=await j('/api/preview',{method:'POST',body:JSON.stringify(b)});t.remove();
  if(playing)playing.classList.remove('playing');
  playing=[...document.querySelectorAll('.card')].find(c=>c.querySelector('.nm').textContent===label)||null;
  audio.src=URL.createObjectURL(blob);
  await audio.play().catch(()=>toast('press ▶ once more to play (browser autoplay block)','wait'))
 }catch(err){t.remove();toast('preview failed: '+err.message,'err',6000)}}
async function install(b,label){const t=toast('⬇ installing '+label+' — downloading model…','wait',0);
 try{S=await j('/api/install',{method:'POST',body:JSON.stringify(b)});t.remove();
  toast('✅ '+label+' is now your system voice — try it in Discord!');refresh()}
 catch(err){t.remove();toast('install failed: '+err.message,'err',8000)}}
const KNOBS=[['NOISE_W',0.4,1.5,0.05,'intonation variety — higher = more expressive'],
 ['NOISE_SCALE',0.3,1.5,0.05,'variation amount'],
 ['LENGTH_SCALE',0.7,1.3,0.01,'speed — lower is faster'],
 ['PITCH',-12,12,1,'semitones (needs RVC)'],
 ['BEST_TAKES',1,3,1,'synthesize N takes, keep most energetic'],
 ['COMP_RATIO',1,12,1,'compressor punch'],
 ['LUFS',-24,-6,1,'output loudness']];
function knobForm(){const k=document.getElementById('knobs');k.innerHTML='';
 for(const[key,lo,hi,st,hint]of KNOBS){const now=(S.config||{})[key];
  const d=document.createElement('div');d.className='knob';
  d.innerHTML='<label>'+key+'<output></output></label><input type=range><div class=hint>'+hint+'</div>';
  const inp=d.querySelector('input');inp.min=lo;inp.max=hi;inp.step=st;
  inp.value=(now!==undefined&&!isNaN(+now))?now:(+lo+ +hi)/2;
  const out=d.querySelector('output');out.textContent=inp.value;
  let tmr;inp.oninput=()=>{out.textContent=inp.value;clearTimeout(tmr);
   tmr=setTimeout(()=>j('/api/config',{method:'POST',body:JSON.stringify({key,value:inp.value})})
    .then(()=>toast(key+' = '+inp.value,'',1400)).catch(e=>toast(e.message,'err')),600)};
  k.appendChild(d)}}
async function sayTest(){toast('🔊 speaking through your system voice…','wait',2000);
 try{const r=await j('/api/say',{method:'POST',body:JSON.stringify({text:'HEY! THIS IS MY NEW VOICE!'})});
  if(r.rc!==0)toast('system speech exited with '+r.rc,'err')}catch(e){toast(e.message,'err')}}
async function doRestore(){if(!confirm('Undo everything StrongSpeak changed? Your system TTS returns to stock.'))return;
 try{await j('/api/restore',{method:'POST'});toast('↩ restored to system defaults');refresh()}
 catch(e){toast(e.message,'err')}}
refresh().catch(e=>toast('server unreachable: '+e.message,'err',9000));
</script></body></html>"""
