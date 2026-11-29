"""Local screen for this automation. Run:  python3 app.py   (opens in your browser; nothing leaves your computer)"""
import json, os, shutil, subprocess, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
WORK, SAMPLE = os.path.join(HERE, "work"), os.path.join(HERE, "sample")
W_IN, W_OUT = os.path.join(WORK, "input"), os.path.join(WORK, "out")
TEXT = (".txt", ".md", ".csv", ".json", ".ics", ".eml", ".xml", ".html")


def files(root):
    out = []
    for d, _, names in os.walk(root):
        for n in sorted(names):
            if not n.startswith("."):
                out.append(os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/"))
    return sorted(out)


def reset():
    shutil.rmtree(WORK, ignore_errors=True)
    shutil.copytree(SAMPLE, W_IN)
    os.makedirs(W_OUT, exist_ok=True)


def safe(root, rel):
    p = os.path.normpath(os.path.join(root, rel))
    return p if p == root or p.startswith(root + os.sep) else None


def read(p):
    return open(p, encoding="utf-8", errors="replace").read()


def run(inputs):
    for name, text in inputs.items():
        p = safe(W_IN, name)
        if p and os.path.exists(p):
            open(p, "w", encoding="utf-8").write(text)
    shutil.rmtree(W_OUT, ignore_errors=True)
    os.makedirs(W_OUT)
    env = dict(os.environ, AFK_INPUT=W_IN, AFK_OUT=W_OUT)
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py")], capture_output=True, text=True, env=env, timeout=60)
    outs = [{"path": f, "html": f.endswith(".html"), "text": read(os.path.join(W_OUT, f))[:200000] if f.endswith(TEXT) else ""}
            for f in files(W_OUT) if f != "seen.json"]
    return {"ok": r.returncode == 0, "log": (r.stdout + r.stderr).replace(W_OUT, "the results list").strip(), "files": outs}


def make_handler(meta):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, body, kind="application/json", code=200, sandbox=False):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if sandbox:
                self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; style-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = unquote(self.path.split("?")[0])
            if path == "/":
                return self.send(PAGE, "text/html")
            if path == "/api/state":
                ins = [{"name": f, "text": read(os.path.join(W_IN, f))} for f in files(W_IN) if f.endswith(TEXT)]
                return self.send(json.dumps(dict(meta, inputs=ins, mail=bool(os.environ.get("SMTP_HOST")))))
            if path.startswith("/out/"):
                p = safe(W_OUT, path[5:])
                if p and os.path.isfile(p):                              # results are shown sandboxed: a result page can never run scripts
                    return self.send(open(p, "rb").read(), "text/html" if p.endswith(".html") else "text/plain", sandbox=True)
            self.send("Not found", "text/plain", 404)

        def local(self):
            """Only this page, on this computer, may press the buttons (another website open in the browser may not)."""
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            return host.split(":")[0] in ("127.0.0.1", "localhost") and (origin is None or origin in ("http://" + host,))

        def do_POST(self):
            if not self.local():
                return self.send("Not allowed", "text/plain", 403)
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/api/run":
                try:
                    return self.send(json.dumps(run(body.get("inputs", {}))))
                except Exception as e:                                   # shown to the person, never a blank screen
                    return self.send(json.dumps({"ok": False, "log": str(e), "files": []}))
            if self.path == "/api/reset":
                reset()
                return self.send("{}")
            self.send("Not found", "text/plain", 404)
    return H


def serve(title, tagline, steps, port=8800):
    reset()
    meta = {"title": title, "tagline": tagline, "steps": steps}
    port = int(os.environ.get("AFK_PORT") or port)
    srv = None
    for p in range(port, port + 40):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), make_handler(meta))
            break
        except OSError:
            continue
    if srv is None:
        sys.exit(f"Ports {port} to {port + 39} are all in use. Close another copy of this app and try again.")
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"{title} is running at {url}  (press Ctrl+C to stop)", flush=True)
    if "--no-open" not in sys.argv:
        threading.Timer(.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Automation</title>
<style>
:root{--bg:#eef1f6;--ink:#1d1d1f;--dim:#5b5b62;--glass:rgba(255,255,255,.58);--edge:rgba(255,255,255,.75);--line:rgba(0,0,0,.14);--field:rgba(255,255,255,.7);--acc:#0071e3;--ok:#1f7a35;--bad:#c0281c;
  --w1:#c9dcff;--w2:#ffd9ec;--w3:#d6f5e6}
@media (prefers-color-scheme:dark){:root{--bg:#0e0f13;--ink:#f5f5f7;--dim:#a3a3ad;--glass:rgba(38,38,44,.55);--edge:rgba(255,255,255,.14);--line:rgba(255,255,255,.22);--field:rgba(0,0,0,.28);--ok:#5fd17d;--bad:#ff7a6e;
  --w1:#1c2f5c;--w2:#4a1f3d;--w3:#123a35}}
:root.dark{--bg:#0e0f13;--ink:#f5f5f7;--dim:#a3a3ad;--glass:rgba(38,38,44,.55);--edge:rgba(255,255,255,.14);--line:rgba(255,255,255,.22);--field:rgba(0,0,0,.28);--ok:#5fd17d;--bad:#ff7a6e;
  --w1:#1c2f5c;--w2:#4a1f3d;--w3:#123a35}
*{box-sizing:border-box;margin:0}
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text",Inter,system-ui,sans-serif;color:var(--ink);background:var(--bg);min-height:100vh;
  background-image:radial-gradient(60vw 50vh at 12% 8%,var(--w1),transparent 70%),radial-gradient(50vw 50vh at 92% 18%,var(--w2),transparent 70%),radial-gradient(60vw 60vh at 55% 105%,var(--w3),transparent 70%);background-attachment:fixed}
main{max-width:1120px;margin:0 auto;padding:32px 16px 48px;display:grid;gap:24px}
.glass{background:var(--glass);-webkit-backdrop-filter:blur(26px) saturate(170%);backdrop-filter:blur(26px) saturate(170%);border:1px solid var(--edge);border-radius:16px;box-shadow:0 1px 2px rgba(0,0,0,.06),0 12px 32px rgba(0,0,0,.10);padding:16px}
h1{font-size:28px;font-weight:650;letter-spacing:-.02em;line-height:1.15}
h2{font-size:15px;font-weight:600}
.dim{color:var(--dim)} .small{font-size:13px}
ol.steps{display:flex;flex-wrap:wrap;gap:8px;list-style:none;padding:0;margin-top:12px;counter-reset:s}
ol.steps li{counter-increment:s;font-size:13px;padding:6px 12px;border-radius:999px;border:1px solid var(--line);background:var(--field)}
ol.steps li::before{content:counter(s) ". ";color:var(--dim)}
.cols{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px;align-items:start}
.head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px;flex-wrap:wrap}
.seg{display:flex;gap:4px;flex-wrap:wrap}
.seg button,.list button{font:inherit;font-size:13px;color:var(--ink);background:transparent;border:1px solid transparent;border-radius:8px;padding:6px 10px;min-height:32px;cursor:pointer;text-align:left}
.seg button[aria-pressed=true],.list button[aria-pressed=true]{background:var(--field);border-color:var(--line);font-weight:600}
textarea,pre,iframe{width:100%;border:1px solid var(--line);border-radius:12px;background:var(--field);color:var(--ink);font:13px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;padding:12px}
textarea{min-height:340px;resize:vertical} pre{min-height:340px;max-height:520px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere} iframe{height:440px;background:#fff;padding:0}
.bar{display:flex;gap:8px;align-items:center;margin-top:12px;flex-wrap:wrap}
.btn{font:inherit;font-weight:600;border-radius:10px;padding:8px 16px;min-height:36px;border:1px solid var(--line);background:var(--field);color:var(--ink);cursor:pointer;transition:transform .12s cubic-bezier(.2,.8,.2,1),opacity .12s}
.btn.primary{background:var(--acc);border-color:transparent;color:#fff}
.btn:active{transform:scale(.97)} .btn[disabled]{opacity:.55;cursor:default}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.status{font-size:13px} .status.ok{color:var(--ok)} .status.bad{color:var(--bad)}
.list{display:flex;flex-direction:column;gap:2px;max-height:150px;overflow:auto;margin-bottom:12px}
.empty{border:1px dashed var(--line);border-radius:12px;padding:32px 16px;text-align:center;min-height:340px;display:grid;place-content:center;gap:4px}
@media (max-width:820px){.cols{grid-template-columns:1fr}h1{font-size:24px}.btn{min-height:44px}textarea{font-size:16px}}
@media (prefers-reduced-transparency:reduce){.glass{background:var(--bg);-webkit-backdrop-filter:none;backdrop-filter:none}}
@media (prefers-reduced-motion:reduce){.btn{transition:none}}
</style></head><body><main>
<header class="glass"><h1 id="t"></h1><p class="dim" id="g" style="margin-top:4px"></p><ol class="steps" id="s"></ol></header>
<div class="cols">
 <section class="glass" aria-labelledby="hi"><div class="head"><h2 id="hi">What goes in</h2><div class="seg" id="tabs" role="group" aria-label="Input files"></div></div>
  <label class="small dim" for="ed" style="display:block;margin-bottom:8px">This is sample data. Change anything, then run it.</label>
  <textarea id="ed" spellcheck="false"></textarea>
  <div class="bar"><button class="btn primary" id="run">Run the automation</button><button class="btn" id="reset">Reset sample data</button><span class="status" id="st" role="status" aria-live="polite"></span></div>
  <p class="small dim" style="margin-top:8px" id="mail"></p></section>
 <section class="glass" aria-labelledby="ho"><div class="head"><h2 id="ho">What comes out</h2><span class="small dim" id="count"></span></div>
  <div id="res"><div class="empty"><strong>Nothing yet</strong><span class="dim">Press “Run the automation” and the files it makes will appear here.</span></div></div></section>
</div></main>
<script>
var S={inputs:[],cur:0,files:[],sel:0}, $=function(i){return document.getElementById(i)};
function tabs(){ $('tabs').innerHTML=''; S.inputs.forEach(function(f,i){ var b=document.createElement('button'); b.textContent=f.name; b.setAttribute('aria-pressed',i===S.cur); b.onclick=function(){ keep(); S.cur=i; tabs(); }; $('tabs').appendChild(b); }); $('ed').value=S.inputs[S.cur]?S.inputs[S.cur].text:''; }
function keep(){ if(S.inputs[S.cur]) S.inputs[S.cur].text=$('ed').value; }
function load(){ return fetch('/api/state').then(function(r){return r.json()}).then(function(d){ document.title=d.title; $('t').textContent=d.title; $('g').textContent=d.tagline; $('s').innerHTML=''; d.steps.forEach(function(x){ var li=document.createElement('li'); li.textContent=x; $('s').appendChild(li); });
  S.inputs=d.inputs; S.cur=0; tabs(); $('mail').textContent='Nothing is sent from this page. Emails are saved as drafts you can read on the right.'; }); }
function show(){ var r=$('res'); if(!S.files.length){ r.innerHTML='<div class="empty"><strong>It ran, but made no files</strong><span class="dim">Check the message under the button, fix the data and run it again.</span></div>'; return; } r.innerHTML='<div class="list" id="fl" role="group" aria-label="Result files"></div><div id="pv"></div>';
  S.files.forEach(function(f,i){ var b=document.createElement('button'); b.textContent=f.path; b.setAttribute('aria-pressed',i===S.sel); b.onclick=function(){ S.sel=i; show(); }; $('fl').appendChild(b); });
  var f=S.files[S.sel], pv=$('pv'); if(f.html){ var fr=document.createElement('iframe'); fr.setAttribute('sandbox',''); fr.title=f.path; fr.src='/out/'+f.path.split('/').map(encodeURIComponent).join('/'); pv.appendChild(fr); } else { var p=document.createElement('pre'); p.textContent=f.text||'(this file is not text)'; p.tabIndex=0; pv.appendChild(p); } }
$('run').onclick=function(){ keep(); var b=this, ins={}; S.inputs.forEach(function(f){ ins[f.name]=f.text; }); b.disabled=true; $('st').className='status'; $('st').textContent='Running…';
  fetch('/api/run',{method:'POST',body:JSON.stringify({inputs:ins})}).then(function(r){return r.json()}).then(function(d){ b.disabled=false; S.files=d.files; var pi=d.files.findIndex(function(f){return f.path==='problems.txt'}); S.sel=pi>=0?pi:Math.max(0,d.files.findIndex(function(f){return f.html}));   /* show the most visual result first */
    if(d.ok){ var ln=d.log.split('\n'); $('st').className='status ok'; $('st').textContent='Done. '+ln[ln.length-1]; $('count').textContent=d.files.length+' files made'; show(); }
    else { $('st').className='status bad'; $('st').textContent='That did not run. Check the sample data for a typo.'; $('count').textContent=''; $('res').innerHTML=''; var p=document.createElement('pre'); p.textContent=d.log; $('res').appendChild(p); } })
  .catch(function(){ b.disabled=false; $('st').className='status bad'; $('st').textContent='The app is not responding. Start it again with python3 app.py.'; }); };
$('reset').onclick=function(){ fetch('/api/reset',{method:'POST',body:'{}'}).then(load).then(function(){ $('st').className='status'; $('st').textContent='Sample data restored.'; }); };
var Q=new URLSearchParams(location.search); if(Q.get('theme')==='dark') document.documentElement.classList.add('dark');   /* ?theme=dark and ?autorun=1 are for taking screenshots */
load().then(function(){ if(Q.get('autorun')) $('run').click(); }).catch(function(){ $('t').textContent='The app is not running'; $('g').textContent='Start it again with: python3 app.py'; });
</script></body></html>"""
