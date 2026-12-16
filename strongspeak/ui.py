"""Local web UI: `ssp ui`. Serves a single-page app on http://127.0.0.1:<port>.

Features: built-in catalog, HuggingFace voice search, in-browser preview
(synthesizes a sample with local piper, nothing installed), one-click install,
prosody knobs, test-through-system-speech, restore. Linux-first; on Windows
the UI lists OneCore/SAPI5 voices and sets the default.
"""
import json
import os
import shutil
import socketserver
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
    quiet = True

    def log_message(self, *a):  # silence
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
                self._send(200, hf.search(q.get("q", [""])[0]))
            elif u.path == "/api/repo":
                repo = q.get("repo", [""])[0]
                self._send(200, hf.voices_in_repo(repo))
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
                wav = self._preview(b)
                self._send(200, wav, "audio/wav")
            elif u.path == "/api/say":
                rc = be.test_speak(b.get("text") or SAMPLE) if hasattr(be, "test_speak") else -1
                self._send(200, {"rc": rc})
            elif u.path == "/api/config":
                be.install_assets(); be.set_config_key(b["key"], str(b["value"]))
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
        else:
            st["win_voices"] = be.list_voices()
            st["win_default"] = str(be.current_default())
        return st

    def _install(self, b, be):
        kind = b.get("kind")
        if not sys.platform.startswith("linux"):
            return self._win_set(b, be)
        if kind == "catalog":
            be.use_voice(b["name"])
        elif kind == "url":
            be.use_voice(b.get("name", "custom"), url=b["url"], json_url=b["json_url"])
        elif kind == "hf":
            pair = (hf.pair_for(b["repo"], b["path"]) if b.get("path")
                    else hf.resolve(b["repo"]))
            if not pair:
                raise SystemExit(f"no piper voice found in {b['repo']}")
            be.use_voice(b.get("name", pair[2]), url=pair[0], json_url=pair[1])
        else:
            raise SystemExit("bad install request")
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
        from .voices import VOICES, onnx_url, json_url
        cache = be.data_dir() / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        if b.get("kind") == "catalog":
            name = b["name"]
            murl, jurl = onnx_url(name), json_url(name)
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
        slug = abs(hash(murl)) % 10**8
        onnx = cache / f"{slug}-{murl.rsplit(chr(47), 1)[-1]}"
        if not onnx.exists():
            for url, dest in ((murl, onnx), (jurl, cache / (onnx.name + ".json"))):
                tmp = tempfile.NamedTemporaryFile(dir=cache, delete=False)
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "strongspeak"}), timeout=300) as r, open(tmp.name, "wb") as f:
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


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>StrongSpeak</title><style>
:root{--bg:#111318;--card:#1a1e26;--tx:#e6e9ef;--dim:#8b93a3;--acc:#5b9dff;--ok:#3ecf8e}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui;background:var(--bg);color:var(--tx)}
header{display:flex;gap:16px;align-items:center;padding:16px 22px;background:var(--card);position:sticky;top:0;z-index:2}
h1{font-size:17px;margin:0}#cur{color:var(--dim);font-size:13px;margin-left:auto;text-align:right}
main{max-width:880px;margin:22px auto;padding:0 16px}
.tabs{display:flex;gap:8px;margin-bottom:14px}.tabs button{background:var(--card);border:1px solid #2a3040;color:var(--tx);padding:7px 14px;border-radius:8px;cursor:pointer}.tabs button.on{border-color:var(--acc);color:var(--acc)}
.row{display:flex;gap:10px;align-items:center;background:var(--card);border:1px solid #232a38;border-radius:10px;padding:10px 14px;margin:8px 0}
.row .grow{flex:1;min-width:0}.n{font-weight:600}.l{color:var(--dim);font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button.mini{background:#232a38;color:var(--tx);border:1px solid #2f3850;border-radius:7px;padding:5px 11px;cursor:pointer}button.mini:hover{border-color:var(--acc)}
button.pri{background:var(--acc);color:#0b1020;border:0;font-weight:600}
input[type=text],input[type=search]{width:100%;padding:10px 13px;border-radius:9px;border:1px solid #2a3040;background:var(--card);color:var(--tx);font-size:14px}
#log{color:var(--dim);font-size:12.5px;min-height:18px;margin:8px 0}#log.err{color:#ff7b7b}
.knobs{display:flex;flex-wrap:wrap;gap:8px}.k{background:var(--card);border:1px solid #232a38;border-radius:9px;padding:8px 10px}.k label{display:block;color:var(--dim);font-size:11px}.k input{width:74px;background:#0e1117;border:1px solid #2a3040;color:var(--tx);border-radius:6px;padding:4px}
audio{height:28px;width:200px}
</style></head><body>
<header><h1>🗣 StrongSpeak</h1><span id="cur"></span>
<button class="mini" onclick="sayTest()">🔊 Test system voice</button>
<button class="mini" onclick="doRestore()">Undo all</button></header>
<main>
<div class="tabs"><button id=t-cat class=on onclick="tab('cat')">Built-in voices</button>
<button id=t-srch onclick="tab('srch')">Find community voices</button>
<button id=t-knb onclick="tab('knb')">Tuning</button></div>
<div id=log></div>
<div id=p-cat><input type=search id=cq placeholder="Filter 30+ built-in Piper voices…" oninput="catList()">
<div id=cat></div></div>
<div id=p-srch style=display:none>
<input type=search id=sq placeholder="Search HuggingFace… e.g. 'japanese', 'jokokeks', 'german male'" onkeydown="if(event.key==='Enter')doSearch()">
<div id=hits></div></div>
<div id=p-knb style=display:none>
<div class=knobs id=knobs></div>
<p style=color:var(--dim)>Knobs apply immediately (hot-reloaded): NOISE_W 0.6–1.5 = expressiveness,
LENGTH_SCALE &lt;1 = faster, PITCH (with RVC) = semitones up/down, BEST_TAKES 1–3 = pick liveliest take.</p></div>
<audio id=ap onended="busy(false)"></audio>
</main>
<script>
let S=null,audio=new Audio();
function log(m,e){const l=document.getElementById('log');l.textContent=m;l.className=e?'err':''}
function busy(b,what){log(b?('⏳ '+what+' — first download can take a minute…'):'')}
async function j(u,o){const r=await fetch(u,o);const c=r.headers.get('content-type')||'';
 if(!r.ok)throw new Error(c.includes('json')?(await r.json()).error:r.status);return c.includes('json')?r.json():r;}
async function refresh(){S=await j('/api/state');
 document.getElementById('cur').innerHTML=S.platform==='win32'
 ?('default: <b>'+(S.win_default||'').split('_').slice(-1)[0]+'</b>')
 :('current voice: <b>'+(S.status.strongspeak_voice||'none — pick one!')+'</b>');
 catList();if(S.platform==='win32')winRows()}
function tab(t){for(const p of['cat','srch','knb']){document.getElementById('p-'+p).style.display=p===t?'block':'none';document.getElementById('t-'+p).className=p===t?'on':''}
 if(t==='knb')knobForm()}
function row(name,label,btns){const d=document.createElement('div');d.className='row';
 d.innerHTML=`<div class=grow><div class=n></div><div class=l>${label||''}</div></div>`;
 d.querySelector('.n').textContent=name;
 for(const[b,cls,fn]of btns){const x=document.createElement('button');x.className='mini '+cls;x.textContent=b;x.onclick=fn;d.appendChild(x)}return d}
function catList(){const f=(document.getElementById('cq').value||'').toLowerCase();
 const c=document.getElementById('cat');c.innerHTML='';
 for(const v of S.catalog.filter(v=>(v.name+v.label).toLowerCase().includes(f)))
  c.appendChild(row(v.name,v.label,[['▶',null,()=>preview({kind:'catalog',name:v.name},v.name)],['Install','pri',()=>install({kind:'catalog',name:v.name},v.name)]]))}
function winRows(){const c=document.getElementById('cat');c.innerHTML='';
 for(const v of S.win_voices)c.appendChild(row(v.name,`${v.api} [${v.lang}]`,[['Set default','pri',()=>j('/api/win/set',{method:'POST',body:JSON.stringify({name:v.name})}).then(refresh).then(()=>log('✅ default set'))])));
 document.getElementById('p-cat').querySelector('input').style.display='none'}
async function doSearch(){busy(1,'searching');const q=document.getElementById('sq').value;
 const h=await j('/api/search?q='+encodeURIComponent(q));busy(0);
 const e=document.getElementById('hits');e.innerHTML=`<p style=color:var(--dim)>${h.length} repos</p>`;
 for(const r of h)e.appendChild(row(r.id,`♥${r.likes} · ${r.downloads} dl`,
  [['browse',null,()=>browse(r.id)]]))}
async function browse(id){busy(1,'listing repo files');const v=await j('/api/repo?repo='+encodeURIComponent(id));busy(0);
 const e=document.getElementById('hits');
 if(!v.length){log('No Piper (.onnx+.json) voices in '+id,true);return}
 const box=document.createElement('div');box.innerHTML=`<p style=color:var(--dim)>${id}:</p>`;
 for(const x of v)box.appendChild(row(x.name,(x.size/1e6).toFixed(0)+' MB',
  [['▶',null,()=>preview({kind:'hf',repo:id,path:x.path,name:x.name},x.name)],['Install','pri',()=>install({kind:'hf',repo:id,path:x.path,name:x.name},x.name)]]));
 e.prepend(box)}
async function preview(b,label){if(S.platform!=='linux'){log('preview needs linux piper',1);return}
 busy(1,'previewing '+label);try{const blob=await j('/api/preview',{method:'POST',body:JSON.stringify(b)});
 busy(0);audio.src=URL.createObjectURL(blob);audio.play()}catch(e){busy(0);log('preview failed: '+e.message,true)}}
async function install(b,label){busy(1,'installing '+label);try{const st=await j('/api/install',{method:'POST',body:JSON.stringify(b)});
 busy(0);S=st;log('✅ '+label+' is now your system voice. Say something in Discord!');refresh()}catch(e){busy(0);log('install failed: '+e.message,true)}}
function knobForm(){const k=document.getElementById('knobs');k.innerHTML='';
 for(const[key,ph]of[['NOISE_W','1.2'],['NOISE_SCALE','1.1'],['LENGTH_SCALE','0.88'],['BEST_TAKES','3'],['COMP','on'],['PITCH','4'],['COMP_RATIO','4'],['LUFS','-15']]){
  const d=document.createElement('div');d.className='k';d.innerHTML=`<label>${key}</label><input placeholder=${ph}>`;
  const i=d.querySelector('input');i.onchange=()=>j('/api/config',{method:'POST',body:JSON.stringify({key,value:i.value})}).then(()=>log('✅ '+key+' set'));k.appendChild(d)}
 const s=document.createElement('div');s.className='k';s.innerHTML='<label>TEST TEXT</label><input id=kt size=14>';k.appendChild(s)}
async function sayTest(){const t=(document.getElementById('kt')||{}).value||'HEY IT\\'S ME, STRONGSPEAK!';
 log('🔊 speaking: '+t);try{const r=await j('/api/say',{method:'POST',body:JSON.stringify({text:t})});log(r.rc==0?'✅ spoken via system voice':'system said rc='+r.rc,r.rc!=0)}catch(e){log(e.message,1)}}
async function doRestore(){if(!confirm('Undo everything StrongSpeak changed? System TTS returns to stock.'))return;
 try{await j('/api/restore',{method:'POST'});log('✅ restored to system defaults');refresh()}catch(e){log(e.message,1)}}
refresh();
</script></body></html>"""
