"""web.static_index: the single-page UI served at "/".

One self-contained HTML document (inline CSS + vanilla JS, **no CDN, no build
step**) so the tool keeps working on an air-gapped incident host.

Layout
------
* header   - brand, version, environment badges, theme toggle
* sidebar  - capability groups (diagnose / repair / salvage / disk / mysql)
* main     - workbench dashboard, one panel per capability, job centre

Every panel is declared in the PANELS array and rendered from that config, so
adding a capability is a data change, not a markup change.
"""

HTML_INDEX = r"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AIDBM · 多引擎数据恢复平台</title>
<style>
/* ===== Linear design system (awesome-design-md / linear.app) =====
   canvas #010102 (deepest dark) + 4-step surface ladder + hairline #23252a
   + single chromatic accent lavender #5e6ad2, ink #f7f8f8, Inter/SF with
   negative tracking.  Semantic green #27a644 for status only. */
:root{
  --canvas:#010102; --canvas-soft:#0f1011; --canvas-soft2:#141516; --canvas-soft3:#18191a;
  --hairline:#23252a; --hairline-strong:#34343a;
  --ink:#f7f8f8; --body-strong:#d0d6e0; --body:#8a8f98; --mute:#62666d; --on-primary:#ffffff;
  /* in-product semantic only */
  --ok:#27a644; --warn:#d9a441; --err:#d7634a;
  --accent:#5e6ad2; --accent-hover:#828fff; --accent-focus:#5e69d1; --accent2:#4c58c4;
  --sans:"Inter","SF Pro Display",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,system-ui,sans-serif;
  --mono:"SF Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,"Courier New",monospace;
  --r-sm:6px; --r-md:8px; --r-lg:12px; --r-xl:16px; --r-pill:9999px;
}
html[data-theme="light"]{
  --canvas:#ffffff; --canvas-soft:#f5f6f6; --canvas-soft2:#f6f7f7; --canvas-soft3:#ebebeb;
  --hairline:#e5e5e5; --hairline-strong:#d4d4d4;
  --ink:#0b0b0f; --body-strong:#3c3c43; --body:#6b6b76; --mute:#8a8f98; --on-primary:#ffffff;
  --accent:#5e6ad2; --accent-hover:#4c58c4;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--canvas);color:var(--ink);font:14px/1.6 var(--sans);
  letter-spacing:-0.05px;}
a{color:var(--ink);text-decoration:none}
::selection{background:var(--accent);color:#fff}
/* ---------- header ---------- */
header{display:flex;align-items:center;gap:14px;height:56px;padding:0 24px;
  background:var(--canvas);border-bottom:1px solid var(--hairline);
  position:sticky;top:0;z-index:30}
.logo{display:flex;align-items:center;gap:9px;font:600 15.5px var(--sans);
  letter-spacing:.02em;color:var(--ink)}
.logo .lg-mark{width:21px;height:21px;flex:0 0 auto}
.logo span{color:var(--mute);font-weight:400;font-size:12.5px;margin-left:1px;letter-spacing:.08em}
@keyframes blink{0%,50%{opacity:1}50.01%,100%{opacity:0}}
.rec{display:flex;align-items:center;gap:7px;font:12px var(--mono);color:var(--body);
  letter-spacing:.08em;text-transform:uppercase}
.rec i{width:8px;height:8px;border-radius:var(--r-pill);background:var(--err);
  box-shadow:0 0 8px var(--err),0 0 2px var(--err);animation:pulse 1.4s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
.badge{padding:3px 9px;border-radius:var(--r-sm);background:var(--canvas-soft);
  border:1px solid var(--hairline);color:var(--body);font:12px var(--mono);letter-spacing:.02em}
.spacer{flex:1}
button,select,input,textarea{font-family:var(--sans);font-size:13px;color:var(--ink)}
button{cursor:pointer;border:1px solid var(--hairline);background:var(--canvas-soft);
  border-radius:var(--r-md);padding:8px 14px;transition:background .12s,border-color .12s,
  color .12s;font-weight:500;letter-spacing:-0.05px}
button:hover{border-color:var(--hairline-strong);background:var(--canvas-soft2);color:var(--ink)}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--on-primary)}
button.primary:hover{background:var(--accent-hover);border-color:var(--accent-hover);color:#fff}
button.primary:active{background:var(--accent-focus)}
button.danger{background:transparent;border-color:var(--err);color:var(--err)}
button.danger:hover{background:var(--err);color:#fff;box-shadow:0 0 14px -2px var(--err)}
button:disabled{opacity:.45;cursor:not-allowed}
input,select,textarea{background:var(--canvas-soft);border:1px solid var(--hairline);
  border-radius:var(--r-sm);padding:8px 10px;width:100%;outline:none;color:var(--ink);
  font-family:var(--mono);font-size:13px}
input:focus,select:focus,textarea:focus{border-color:var(--accent);
  box-shadow:0 0 0 3px rgba(47,109,255,.16)}
select option{background:var(--canvas-soft);color:var(--ink)}
/* ---------- layout ---------- */
.wrap{display:flex;min-height:calc(100vh - 49px)}
nav{width:242px;flex:0 0 242px;background:var(--canvas-soft);border-right:1px solid var(--hairline);
  padding:10px 10px;overflow-y:auto}
.nav-top{display:flex;align-items:center;gap:11px;padding:11px 12px;margin-top:2px;
  font:500 15px var(--sans);color:var(--body-strong);cursor:pointer;border-radius:var(--r-sm);
  user-select:none;transition:background .12s,color .12s;letter-spacing:-0.1px}
.nav-top:hover{background:var(--canvas-soft2);color:var(--ink)}
.nav-top svg{flex:0 0 18px;width:18px;height:18px;stroke:var(--body);transition:stroke .12s}
.nav-top:hover svg{stroke:var(--ink)}
.nav-top .caret{margin-left:auto;flex:0 0 auto;display:inline-flex;width:12px;height:12px;
  color:var(--mute);transition:transform .15s}
.nav-top .caret.closed{transform:rotate(-90deg)}
.nav-top .eng{flex:0 0 auto;margin-left:auto;padding:1px 7px;border-radius:var(--r-pill);
  background:var(--canvas-soft2);color:var(--body);font:400 10.5px var(--mono);letter-spacing:.04em;
  border:1px solid var(--hairline)}
.nav-top .caret+.eng,.nav-top .eng:last-child{margin-left:auto}
.nav-grp .nav-sub{display:block;padding:1px 0 4px}
.nav-grp.closed .nav-sub{display:none}
.nav-mini{font:500 10.5px var(--sans);color:var(--mute);text-transform:uppercase;
  letter-spacing:.08em;margin:8px 10px 3px;padding-left:32px}
nav a.itm{display:flex;align-items:center;gap:8px;padding:7px 10px 7px 40px;border-radius:var(--r-sm);
  color:var(--body);font-size:14px;letter-spacing:-0.05px;transition:background .12s,color .12s;
  position:relative}
nav a.itm:hover{background:var(--canvas-soft2);color:var(--ink)}
nav a.itm.on{background:var(--canvas-soft2);color:var(--ink);font-weight:500}
nav a.itm.on::before{content:"";position:absolute;left:0;top:6px;bottom:6px;width:3px;
  border-radius:2px;background:var(--accent)}
nav .badge-sec{display:block;font:500 11px var(--sans);color:var(--mute);
  padding:8px 10px 2px;letter-spacing:-0.05px}
nav a .eng{margin-left:auto;flex:0 0 auto;font:600 9px/1 var(--mono);letter-spacing:.08em;
  color:var(--mute);border:1px solid var(--hairline);border-radius:var(--r-sm);
  padding:2px 4px;background:var(--canvas)}
nav a:hover .eng,nav a.on .eng{color:var(--ink);border-color:var(--body)}
main{flex:1;padding:22px 26px;min-width:0}
h2{margin:0 0 4px;font-size:22px;font-weight:600;letter-spacing:-0.6px;line-height:1.2}
.sub{color:var(--body);font:13px var(--mono);margin-bottom:18px}
/* ---------- cards ---------- */
.card{background:var(--canvas-soft);border:1px solid var(--hairline);border-radius:var(--r-lg);
  padding:24px;margin-bottom:16px}
.card h3{margin:0 0 12px;font:500 14.5px var(--sans);display:flex;align-items:center;gap:8px;
  letter-spacing:-0.3px;color:var(--ink)}
.card h3::before{content:"";width:6px;height:6px;border-radius:2px;background:var(--accent)}
.grid{display:grid;gap:14px}
.g2{grid-template-columns:repeat(auto-fit,minmax(320px,1fr))}
.g3{grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.stat{background:var(--canvas);border:1px solid var(--hairline);border-radius:var(--r-md);padding:14px}
.stat b{display:block;font:500 22px/1 var(--mono);color:var(--ink);letter-spacing:-.02em;
  text-shadow:0 0 16px rgba(247,245,240,.32)}
.stat span{color:var(--body);font:12px var(--mono)}
/* ---------- forms ---------- */
.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}
.f label{display:block;font:12px var(--mono);color:var(--mute);margin-bottom:5px;letter-spacing:.02em}
.hint{font:11px var(--mono);color:var(--mute);margin-top:4px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;margin-top:16px}
.chk{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--body)}
.chk input{width:auto}
/* ---------- results ---------- */
pre{background:var(--canvas);border:1px solid var(--hairline);border-radius:var(--r-md);
  padding:14px;overflow:auto;max-height:440px;font:12px/1.55 var(--mono);color:var(--body-strong);
  margin:0;text-shadow:0 0 10px rgba(247,245,240,.10)}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--hairline);
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:340px}
th{color:var(--body);font:500 12px var(--sans);letter-spacing:-0.05px}
tr:hover td{background:var(--canvas-soft2)}
.kv{display:grid;grid-template-columns:max-content 1fr;gap:5px 16px;font:13px var(--mono)}
.kv div:nth-child(odd){color:var(--mute)}
.kv div:nth-child(even){color:var(--body-strong)}
.ok{color:var(--ok)}.err{color:var(--err)}.warn{color:var(--warn)}
.pill{padding:2px 8px;border-radius:var(--r-pill);font:11px var(--mono);border:1px solid var(--hairline);color:var(--body)}
/* ---------- jobs ---------- */
.bar{height:5px;background:var(--canvas);border-radius:var(--r-pill);overflow:hidden;border:1px solid var(--hairline)}
.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--accent),#5f9dff);
  width:0;transition:.3s;box-shadow:0 0 10px rgba(47,109,255,.5)}
.bar.indet i{width:35%!important;animation:slide 1.1s infinite}
@keyframes slide{0%{margin-left:-35%}100%{margin-left:100%}}
.job{border:1px solid var(--hairline);border-radius:var(--r-md);padding:12px;margin-bottom:8px;background:var(--canvas)}
.job .t{display:flex;justify-content:space-between;font:12.5px var(--mono);margin-bottom:7px}
.job .log{font:11px var(--mono);color:var(--body);max-height:110px;overflow:auto;margin-top:7px;white-space:pre-wrap}
/* ---------- terminal mockup (product screenshot panel) ---------- */
.term-card{padding:0;overflow:hidden;background:var(--canvas-soft);
  border:1px solid var(--hairline);border-radius:var(--r-lg)}
.term{background:var(--canvas);border:none;border-radius:var(--r-lg);overflow:hidden}
.term-bar{display:flex;align-items:center;gap:7px;padding:10px 14px;background:var(--canvas-soft2);
  border-bottom:1px solid var(--hairline)}
.term-bar .dot{width:11px;height:11px;border-radius:var(--r-pill)}
.term-bar .dot.r{background:#b8584a}.term-bar .dot.y{background:#c89a3c}.term-bar .dot.g{background:#6f9a52}
.term-t{margin-left:8px;font:12px var(--mono);color:var(--body)}
.term-body{background:var(--canvas);border:none;max-height:none;margin:0;padding:16px 18px;
  font:13px/1.65 var(--mono);color:var(--body-strong);min-height:158px}
.term-body .caret{display:inline-block;color:var(--accent-hover);animation:blink 1.05s steps(1) infinite}
/* ---------- misc ---------- */
#toasts{position:fixed;right:18px;bottom:18px;z-index:99;display:flex;flex-direction:column;gap:8px}
.toast{background:var(--canvas-soft);border:1px solid var(--hairline-strong);border-left:3px solid var(--accent);
  border-radius:var(--r-md);padding:10px 14px;min-width:240px;max-width:420px;font-size:13px;
  box-shadow:0 8px 24px -8px rgba(0,0,0,.5)}
.toast.ok{border-left-color:var(--ok)}.toast.err{border-left-color:var(--err)}
.mask{position:fixed;inset:0;background:rgba(1,1,2,.72);backdrop-filter:blur(3px);display:none;
  align-items:center;justify-content:center;z-index:50}
.mask.on{display:flex}
.modal{background:var(--canvas-soft);border:1px solid var(--hairline);border-radius:var(--r-lg);
  padding:20px;width:min(560px,92vw);max-height:80vh;overflow:auto;
  box-shadow:0 20px 50px -12px rgba(0,0,0,.6)}
.filebar{display:flex;gap:8px;align-items:center;background:var(--canvas-soft);
  border:1px solid var(--hairline);border-radius:var(--r-md);padding:9px 11px;margin-bottom:18px;flex-wrap:wrap}
.filebar input{flex:1;min-width:220px;background:transparent;border:none}
.filebar input:focus{box-shadow:none}
/* ---------- login (enterprise split-screen, ref: huawei/aliyun console) ---------- */
.loginwrap{position:fixed;inset:0;z-index:60;display:none;
  background:
    radial-gradient(1100px 620px at 12% 8%, rgba(45,110,255,.20), transparent 62%),
    radial-gradient(900px 520px at 88% 92%, rgba(0,210,255,.09), transparent 55%),
    linear-gradient(132deg,#0a1428 0%,#0e2140 52%,#081226 100%)}
.loginwrap::before{content:"";position:absolute;inset:0;pointer-events:none;
  background-image:
    linear-gradient(rgba(255,255,255,.032) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.032) 1px, transparent 1px);
  background-size:48px 48px}
.login-left{flex:1.15;display:flex;align-items:center;justify-content:center;
  padding:48px;position:relative;z-index:1;min-width:0}
.lg-brand{max-width:470px}
.lg-logo{display:flex;align-items:center;gap:16px}
.lg-logo svg{width:56px;height:56px;filter:drop-shadow(0 4px 18px rgba(59,125,255,.45))}
.lg-name{font-size:36px;font-weight:600;letter-spacing:.10em;color:#f2f6ff;line-height:1.15}
.lg-sub{font-size:13px;color:#8fa9d8;letter-spacing:.42em;margin-top:3px}
.lg-tag{margin:30px 0 30px;font-size:17.5px;color:#d6e3ff;letter-spacing:.02em}
.lg-feats{list-style:none;margin:0;padding:0}
.lg-feats li{display:flex;gap:14px;margin-bottom:15px;color:#9db4dd;font-size:13.5px;line-height:1.65}
.lg-feats b{color:#eef3ff;font-weight:600;flex:0 0 58px}
.lg-feats i{font-style:normal;color:#3b7dff;font-weight:600}
.lg-boot{margin-top:34px;border-top:1px solid rgba(255,255,255,.09);padding-top:16px}
.lg-boot div{opacity:0;animation:bootin .5s ease-out forwards;
  font:11.5px/1.9 var(--mono);color:#7e94c2;letter-spacing:.04em}
.lg-boot .ok{color:#5fd08a}
@keyframes bootin{from{opacity:0;transform:translateX(-8px)}to{opacity:1;transform:none}}
.login-right{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;
  background:rgba(244,248,255,.045);backdrop-filter:blur(5px);position:relative;z-index:1;min-width:0}
.logincard{width:min(392px,90vw);background:#ffffff;color:#1b2740;border-radius:12px;
  padding:38px 36px 30px;box-shadow:0 30px 80px -24px rgba(2,10,30,.65)}
.lg-card-title{font-size:23px;font-weight:600;color:#101c33;letter-spacing:.01em}
.lg-card-sub{margin:6px 0 26px;font-size:13px;color:#7c8aa8}
.logincard label{display:block;font-size:12.5px;color:#54678c;margin:0 0 6px;font-weight:500}
.logincard input{background:#f4f7fc;border:1px solid #d9e2f1;color:#1b2740;
  border-radius:7px;padding:11px 12px;font-size:14px;font-family:var(--sans)}
.logincard input::placeholder{color:#a9b6cf}
.logincard input:focus{border-color:#2b6bff;box-shadow:0 0 0 3px rgba(43,107,255,.14);
  background:#fff;outline:none}
.logincard .primary{margin-top:26px;width:100%;padding:12px;border:none;border-radius:7px;
  background:linear-gradient(135deg,#2f6dff,#1c4fd8);color:#fff;font-size:15px;font-weight:600;
  letter-spacing:.28em;text-indent:.28em}
.logincard .primary:hover{background:linear-gradient(135deg,#3f7bff,#2a5ce6);
  box-shadow:0 8px 22px -8px rgba(43,107,255,.65)}
.logincard .hint{color:#8a97b4;font-size:12px}
.lg-foot{margin-top:26px;font-size:12px;color:#5f739c;letter-spacing:.05em}
@media(max-width:960px){.login-left{display:none}.login-right{flex:1}}
@media(max-width:820px){nav{display:none}.wrap{flex-direction:column}}
</style>
</head>
<body>
<header>
  <div class="logo"><svg viewBox="0 0 24 24" fill="none" class="lg-mark"><path d="M12 1.6l9.1 5.2v10.4L12 22.4l-9.1-5.2V6.8L12 1.6z" stroke="#5e6ad2" stroke-width="1.5"/><path d="M7.6 12h7.6M12.2 8.2l3.8 3.8-3.8 3.8" stroke="#828fff" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>AIDBM<span>多引擎数据恢复平台</span></div>
  <div class="rec"><i></i>incident · live</div>
  <span class="badge" id="ver">v-</span>
  <span class="badge" id="env">环境检测…</span>
  <div class="spacer"></div>
  <span class="badge" id="lic" style="display:none"></span>
  <span class="badge" id="who" style="display:none"></span>
  <button id="logout" style="display:none">退出</button>
  <button id="theme">切换主题</button>
</header>

<div class="wrap">
  <nav id="nav"></nav>
  <main>
    <div class="filebar">
      <input id="gfile" placeholder="当前目标文件/设备路径（全局共用），例如 /evidence/sdb1.img 或 /opt/mysql/data/t1.ibd">
      <button onclick="browse()">浏览</button>
      <button onclick="document.getElementById('upfile').click()">上传本地文件</button>
      <input type="file" id="upfile" style="display:none" onchange="doUpload(this)">
      <button onclick="loadInfo()">载入信息</button>
    </div>
    <div id="view"></div>
  </main>
</div>

<div class="mask" id="mask"><div class="modal" id="modal"></div></div>
<div id="toasts"></div>

<div class="loginwrap" id="login">
  <div class="login-left">
    <div class="lg-brand">
      <div class="lg-logo">
        <svg viewBox="0 0 24 24" fill="none">
          <defs><linearGradient id="lgG" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stop-color="#4f8dff"/><stop offset="1" stop-color="#1c4fd8"/>
          </linearGradient></defs>
          <path d="M12 1.6l9.1 5.2v10.4L12 22.4l-9.1-5.2V6.8L12 1.6z" stroke="url(#lgG)" stroke-width="1.5"/>
          <path d="M7.6 12h7.6M12.2 8.2l3.8 3.8-3.8 3.8" stroke="#5f9dff" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <div>
          <div class="lg-name">AIDBM</div>
          <div class="lg-sub">数据恢复平台</div>
        </div>
      </div>
      <div class="lg-tag">在数据灾难现场，把业务救回来。</div>
      <ul class="lg-feats">
        <li><b>多引擎</b><span><i>Oracle</i> · <i>MySQL</i> · <i>PostgreSQL</i> · <i>达梦</i> · <i>金仓</i> · <i>Linux 文件系统</i>，一个平台全覆盖</span></li>
        <li><b>零依赖</b><span>纯标准库实现，离线主机直接运行，事后投送</span></li>
        <li><b>全流程</b><span>止血冻结 → 证据镜像 → 扫描雕刻 → 行级恢复</span></li>
      </ul>
      <div class="lg-boot">
        <div style="animation-delay:.15s"><span class="ok">[ OK ]</span> engine: oracle · mysql · ext4</div>
        <div style="animation-delay:.45s"><span class="ok">[ OK ]</span> offline carve registry loaded</div>
        <div style="animation-delay:.75s"><span class="ok">[ OK ]</span> session gateway ready</div>
      </div>
    </div>
  </div>
  <div class="login-right">
    <div class="logincard">
      <div class="lg-card-title">欢迎登录</div>
      <div class="lg-card-sub">AIDBM · 多引擎数据恢复控制台</div>
      <div class="f"><label>用户名</label><input id="lg_user" autocomplete="username" placeholder="请输入用户名"></div>
      <div class="f" style="margin-top:16px"><label>密码</label><input id="lg_pass" type="password" autocomplete="current-password" placeholder="请输入密码"></div>
      <button class="primary" id="lg_go">登录</button>
      <div class="hint" id="lg_msg" style="margin-top:12px;color:#c9483a"></div>
      <div class="hint" style="margin-top:8px">默认账号 admin / obf-recovery（环境变量 OBF_WEB_USER / OBF_WEB_PASS 可覆盖）</div>
    </div>
    <div class="lg-foot">© 2026 AIDBM · 多引擎数据恢复平台 · AI DATA RESCUE CONSOLE</div>
  </div>
</div>

<script>
/* ============================ helpers ============================ */
const $ = (s)=>document.querySelector(s);
const esc = (s)=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

function toast(msg,type){
  const d=document.createElement('div');
  d.className='toast '+(type||'');d.textContent=msg;
  $('#toasts').appendChild(d);
  setTimeout(()=>{d.style.opacity=0;setTimeout(()=>d.remove(),300)},type==='err'?6000:3200);
}
async function api(path,data){
  const body=new URLSearchParams();
  for(const k in (data||{})){const v=data[k];if(v!==''&&v!=null)body.append(k,v);}
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body});
  if(r.status===401){showLogin();throw 'unauthorized';}
  return await r.json();
}
async function apiGet(path){
  const r=await fetch(path);
  if(r.status===401){showLogin();throw 'unauthorized';}
  return await r.json();
}
async function apiGetStatus(path){
  // 同 apiGet，但把 HTTP 状态码带回来：授权页要能区分「接口挂了」和「未授权」。
  const r=await fetch(path);
  let json=null;
  try{ json=await r.json(); }catch(e){}
  return {status:r.status,json:json};
}

function confirmBox(title,text,okText,cb){
  $('#modal').innerHTML=
    '<h3>'+esc(title)+'</h3><p style="color:var(--fg-dim);font-size:13px">'+esc(text)+'</p>'+
    '<div class="row"><button class="danger" id="mok">'+esc(okText||'确认执行')+'</button>'+
    '<button onclick="closeMask()">取消</button></div>';
  $('#mok').onclick=()=>{closeMask();cb();};
  $('#mask').classList.add('on');
}
function closeMask(){$('#mask').classList.remove('on');}

/* ============================ state ============================ */
const state={file:'',panel:'home',jobs:[]};
const gfile=()=>$('#gfile').value.trim();

/* ============================ panels ============================ */
/* kind: sync -> POST endpoint ; job -> /api/job/submit with task= */
const PANELS=[
 {id:'home',grp:'总览',name:'工作台',kind:'custom'},
 {id:'jobs',grp:'总览',name:'任务中心',kind:'custom'},
 {id:'activate',grp:'总览',name:'激活授权',kind:'custom'},
 {id:'audit',grp:'总览',name:'审计日志',kind:'custom'},
 {id:'recoveries',grp:'总览',name:'恢复记录',kind:'custom'},

 {id:'live',grp:'在线纳管',name:'实例纳管',kind:'custom'},

 {id:'info',grp:'Oracle · 诊断',name:'文件/块信息',kind:'sync',ep:'/api/load',
  fields:[{n:'file',l:'文件',t:'file'},{n:'block',l:'块号',t:'num',d:'1'},
          {n:'hex',l:'包含 hexdump',t:'check'}],
  hint:'读取 block 1 文件头与指定块信息'},

 {id:'dbv',grp:'Oracle · 诊断',name:'全文件体检 (dbv)',kind:'job',task:'repair.scanall',
  fields:[{n:'file',l:'文件',t:'file'}],
  hint:'统计 tailchk / checksum / rdba / soft corrupted 四类错误'},

 {id:'repair',grp:'Oracle · 修复',name:'坏块修复',kind:'sync',ep:'/api/repair',
  fields:[{n:'file',l:'文件',t:'file'},
          {n:'action',l:'动作',t:'sel',o:['analyze','fix','scanall'],d:'analyze'},
          {n:'blocks',l:'块号列表',t:'text',ph:'5 6 7 或 5,6,7'},
          {n:'force',l:'FORCE（允许改原始文件）',t:'check'}],danger:true,
  hint:'fix 会写盘：务必先复制副本'},

 {id:'tailchk',grp:'Oracle · 修复',name:'强制 tailchk',kind:'sync',ep:'/api/tailchk',
  fields:[{n:'file',l:'文件',t:'file'},{n:'block',l:'块号',t:'num',d:'1'},
          {n:'force',l:'FORCE',t:'check'}],danger:true},

 {id:'checksum',grp:'Oracle · 修复',name:'重算 checksum',kind:'sync',ep:'/api/checksum',
  fields:[{n:'file',l:'文件',t:'file'},{n:'block',l:'块号',t:'num',d:'1'},
          {n:'force',l:'FORCE',t:'check'}],danger:true},

 {id:'modify',grp:'Oracle · 修复',name:'修改字段',kind:'sync',ep:'/api/modify',
  fields:[{n:'file',l:'文件',t:'file'},{n:'block',l:'块号',t:'num',d:'1'},
          {n:'field',l:'字段',t:'text',ph:'dbname / tsname / fno / csc ...'},
          {n:'value',l:'新值'},{n:'force',l:'FORCE',t:'check'}],danger:true,
  hint:'26 个字段：chk_bas chk_wrp ccc cpc sta cptime seq rdba bas_kcbh wrp_kcbh rlc rls_bas rls_wrp crs_bas crs_wrp dbname tsname dbi rdb fsz fno rfn tsn crt cvn csq'},

 {id:'rebuildhdr',grp:'Oracle · 修复',name:'重建文件头（无备份）',kind:'sync',ep:'/api/rebuildhdr',
  fields:[{n:'file',l:'文件',t:'file'},
          {n:'VERS',l:'版本',t:'sel',o:['','9i','10g','11g','12c','18c','19c','21c','23ai']},
          {n:'DBNAME',l:'数据库名'},{n:'TSNAME',l:'表空间名'},
          {n:'FNO',l:'文件号'},{n:'BLKSIZE',l:'块大小',t:'num',d:'8192'},
          {n:'AUTO',l:'AUTO 推断 fno/rfn',t:'check'},
          {n:'force',l:'FORCE',t:'check'}],danger:true,
  hint:'文件头被清零/勒索损坏时重建；BLKSIZE 务必显式指定'},

 {id:'fixblock0',grp:'Oracle · 修复',name:'重建块 0 (OS 头)',kind:'sync',ep:'/api/fixblock0',
  fields:[{n:'file',l:'文件',t:'file'},{n:'BLKSIZE',l:'块大小',t:'num',d:'8192'},
          {n:'force',l:'FORCE',t:'check'}],danger:true},

 {id:'backup',grp:'Oracle · 修复',name:'备份块',kind:'sync',ep:'/api/backup',
  fields:[{n:'file',l:'文件',t:'file'},{n:'block',l:'块号',t:'num',d:'1'}]},

 {id:'copy',grp:'Oracle · 修复',name:'复制块到另一文件',kind:'sync',ep:'/api/copy',
  fields:[{n:'src',l:'源文件',t:'file'},{n:'src_blk',l:'源块号',t:'num'},
          {n:'dst',l:'目标文件'},{n:'dst_blk',l:'目标块号',t:'num'},
          {n:'force',l:'FORCE',t:'check'}],danger:true},

 {id:'octl',grp:'Oracle · 数据挖掘',name:'① 控制文件信息',kind:'sync',ep:'/api/ctl',
  fields:[{n:'file',l:'控制文件',t:'file'},
          {n:'DIR',l:'与磁盘目录对照（缺/多文件）'}],
  hint:'对标 pgder「控制文件信息」：DBID/块大小/数据文件与日志清单；填 DIR= 出 MISSING/EXTRA 对照'},
 {id:'odbf',grp:'Oracle · 数据挖掘',name:'② 物理数据文件信息',kind:'sync',ep:'/api/load',
  fields:[{n:'file',l:'数据文件（含 SYSTEM）',t:'file'},
          {n:'block',l:'查看块号',t:'num',d:'1'}],
  hint:'对标 pgder「物理数据文件信息」：读文件头与指定块，坏块可直接看十六进制'},
 {id:'odict',grp:'Oracle · 数据挖掘',name:'③ 实例/表信息（离线字典）',kind:'sync',ep:'/api/dict',
  fields:[{n:'file',l:'SYSTEM 数据文件',t:'file'},
          {n:'action',l:'动作',t:'sel',o:['tables','scan'],d:'tables'},
          {n:'ALL',l:'含系统/回收站表',t:'check'}],
  hint:'对标 pgder「TabName/表结构」：SYSTEM 文件直接读出 schema.表名/列名/obj#，拿表名去第④步挖掘'},
 {id:'odig',grp:'Oracle · 数据挖掘',name:'④ 挖掘数据（按表名/OID）',kind:'job',task:'oracle.unload',
  fields:[{n:'file',l:'表所在数据文件',t:'file'},
          {n:'NAME',l:'TabName 表名',ph:'SCOTT.DEPT 或 DEPT'},
          {n:'SYSTEM',l:'SYSTEM 数据文件（离线字典，可选）'},
          {n:'OBJ',l:'或 data_object_id',t:'num'},
          {n:'SCN',l:'SCN 范围',ph:'min-max'},
          {n:'LIMIT',l:'预览行数',t:'num'},
          {n:'FORMAT',l:'格式',t:'sel',o:['csv','sqlldr'],d:'csv'},
          {n:'DELETED',l:'含已删行',t:'check'},
          {n:'OUTPUT',l:'输出文件',ph:'/tmp/dept.csv'}],
  hint:'对标 pgder「挖掘数据/导出数据」：按表名或 OID 抽行；填 SYSTEM= 即可用离线字典解析列名'},

 {id:'unload',grp:'Oracle · 数据抢救（高级）',name:'块范围行级卸载 (unload)',kind:'job',task:'unload',
  fields:[{n:'file',l:'文件',t:'file'},
          {n:'start',l:'起始块',t:'num',d:'2'},{n:'end',l:'结束块',t:'num',d:'0'},
          {n:'OUTPUT',l:'输出路径'},{n:'FORMAT',l:'格式',t:'sel',o:['csv','sqlldr']},
          {n:'deleted',l:'包含已删除行',t:'check'}],
  hint:'Oracle 误删行/段内数据直接抽成 CSV'},

 {id:'dict',grp:'Oracle · 数据抢救（高级）',name:'字典扫描 (dict)',kind:'job',task:'dict.scan',
  fields:[{n:'file',l:'文件',t:'file'},{n:'OUTPUT',l:'输出 CSV'}],
  hint:'启发式解析 obj$ / tab$ / col$'},

 {id:'extent',grp:'Oracle · 数据抢救（高级）',name:'段 extent 扫描（TRUNCATE）',kind:'job',task:'extent.scan',
  fields:[{n:'file',l:'文件',t:'file'},{n:'OUTPUT',l:'输出 CSV'}],
  hint:'段头 extent map 自校验解析，用于 TRUNCATE 后抢救'},

 {id:'asm',grp:'Oracle · 数据抢救（高级）',name:'ASM 磁盘解析',kind:'job',task:'asm.scan',
  fields:[{n:'file',l:'ASM 磁盘/镜像',t:'file'},{n:'MAXAU',l:'最大 AU 数',t:'num',d:'0'},
          {n:'OUTPUT',l:'输出 CSV'}],
  hint:'只读解析，AU 级分类并定位盘内数据文件'},

 {id:'scandev',grp:'Oracle · 磁盘/勒索',name:'磁盘扫描 (scandev)',kind:'job',task:'scandev',
  fields:[{n:'paths',l:'路径（空格/逗号分隔）',t:'text',ph:'/dev/sdb1 /evidence/x.img'},
          {n:'BLKSIZE',l:'块大小',t:'num',d:'8192'},
          {n:'ENDIAN',l:'端序',t:'sel',o:['BIG','LITTLE']},
          {n:'MAXBLK',l:'最大块数',t:'num',d:'0'},
          {n:'OUTPUT',l:'输出 scan.json',d:'scan.json'}],
  hint:'扫描磁盘/镜像中的 Oracle 块'},

 {id:'recoverdev',grp:'Oracle · 磁盘/勒索',name:'重建数据文件 (recoverdev)',kind:'job',task:'recoverdev',
  fields:[{n:'scan_json',l:'scan.json 路径',d:'scan.json'},
          {n:'DBNAME',l:'数据库名'},{n:'ID',l:'文件 ID'},
          {n:'OUTPUT',l:'输出数据文件'},
          {n:'SKIPENCRYPTED',l:'跳过加密块（勒索）',t:'check'},
          {n:'ENTROPY',l:'熵阈值',d:'7.8'}]},


 {id:'diskparts',grp:'Linux · 文件系统',name:'① 磁盘分区自动识别',kind:'sync',ep:'/api/disk/partitions',
  fields:[{n:'file',l:'磁盘/分区镜像',t:'file'},
          {n:'SECTOR',l:'逻辑扇区',t:'sel',o:['','512','4096']}],
  hint:'GPT 头与数组 CRC 校验；MBR/EBR；NTFS/ext4/XFS 签名识别。歧义布局需指定扇区。'},
 {id:'diskpreview',grp:'Linux · 文件系统',name:'② 文件恢复候选预览',kind:'sync',ep:'/api/disk/preview',
  fields:[{n:'file',l:'磁盘/分区镜像',t:'file'},
          {n:'PARTITION',l:'分区 ID（先识别；单一文件系统可留空）'},
          {n:'SECTOR',l:'逻辑扇区',t:'sel',o:['','512','4096']},
          {n:'NAME',l:'文件名模式',ph:'*.mdf 或 *.ibd'},
          {n:'DB_ONLY',l:'仅按数据库文件扩展名筛选',t:'check'},
          {n:'ALL',l:'NTFS 同时包含活动文件',t:'check'},
          {n:'BACKUP_BOOT',l:'NTFS 主引导损坏时读取备份',t:'check'},
          {n:'MFT_MIRROR',l:'允许 MFTMirr 引导回退',t:'check'},
          {n:'MAX_RECORDS',l:'NTFS 最大扫描记录（留空=全部）',t:'num'}],
  hint:'先选择分区再预览。数据库筛选依据文件名，不代表数据库一致性校验。大镜像预览可能耗时。'},
 {id:'diskrecover',grp:'Linux · 文件系统',name:'③ 选择导出与校验',kind:'job',task:'disk.recover',
  fields:[{n:'file',l:'磁盘/分区镜像',t:'file'},
          {n:'PARTITION',l:'分区 ID（先识别；单一文件系统可留空）'},
          {n:'SECTOR',l:'逻辑扇区',t:'sel',o:['','512','4096']},
          {n:'NAME',l:'文件名模式',ph:'*.mdf 或 *.ibd'},
          {n:'DB_ONLY',l:'仅按数据库文件扩展名筛选',t:'check'},
          {n:'ALL',l:'NTFS 同时包含活动文件',t:'check'},
          {n:'BACKUP_BOOT',l:'NTFS 主引导损坏时读取备份',t:'check'},
          {n:'MFT_MIRROR',l:'允许 MFTMirr 引导回退',t:'check'},
          {n:'MAX_RECORDS',l:'NTFS 最大扫描记录（留空=全部）',t:'num'},
          {n:'IDS',l:'候选 ID（逗号分隔，留空为全部匹配项）'},
          {n:'OUT',l:'输出根目录（每任务独立目录）'}],
  hint:'使用预览选择的 ID 导出。任务中心查看进度/取消；结果包含 SHA-256 和风险报告。'},
 {id:'diskverify',grp:'Linux · 文件系统',name:'④ 恢复报告 SHA-256 复验',kind:'sync',ep:'/api/disk/verify',
  fields:[{n:'file',l:'recovery-report.json 路径',t:'file'}],
  hint:'独立重读已恢复文件，比对报告中的预期 SHA-256 和大小。'},

 {id:'lcarve',grp:'Linux · 文件系统',name:'文件雕刻 (carve)',kind:'job',task:'linux.carve',
  fields:[{n:'file',l:'镜像/设备',t:'file'},
          {n:'TYPES',l:'类型过滤',t:'text',ph:'oracle,zip,png（留空=全部）'},
          {n:'MINCONF',l:'最小置信度',d:'0'},
          {n:'ALL',l:'连已占用块一起扫',t:'check'},
          {n:'OUT',l:'输出目录（务必放另一块盘）'}],
  hint:'ext4 误删后按内容恢复；只搜空闲块，不误报活文件'},

 {id:'lscan',grp:'Linux · 文件系统',name:'inode/journal 扫描',kind:'job',task:'linux.scan',
  fields:[{n:'file',l:'ext4 镜像',t:'file'},{n:'OUT',l:'输出目录'}],
  hint:'目录项已删但 inode/journal 仍有残留时优先用这个'},

 {id:'limage',grp:'Linux · 文件系统',name:'制作证据镜像',kind:'job',task:'linux.image',
  fields:[{n:'file',l:'源设备/文件',t:'file'},{n:'OUT',l:'目标镜像（另一块盘）'},
          {n:'BS',l:'块大小',d:'4M'}],
  hint:'先冻结再镜像；之后所有操作只针对镜像'},

 {id:'lro',grp:'Linux · 文件系统',name:'冻结为只读（止血）',kind:'sync',ep:'/api/linux/ro',
  fields:[{n:'file',l:'挂载点或块设备',t:'file'}],danger:true,
  hint:'事故后第一步：阻止继续写入覆盖待救数据'},

 {id:'llsof',grp:'Linux · 文件系统',name:'已删但被进程持有',kind:'sync',ep:'/api/linux/lsof',
  fields:[{n:'NAME',l:'文件名过滤'},{n:'OUT',l:'恢复到目录（留空=仅列出）'}],
  hint:'文件仍被打开时，字节 100% 完整，最优先'},

 {id:'ltypes',grp:'Linux · 文件系统',name:'支持雕刻的类型',kind:'sync',ep:'/api/linux/types'},

 {id:'mtables',grp:'MySQL · 数据挖掘',name:'① 表浏览（SDI 字典）',kind:'sync',ep:'/api/mysql/tables',
  fields:[{n:'file',l:'.ibd 文件（8.0+ 内嵌 SDI）',t:'file'},
          {n:'PAGESIZE',l:'页大小',t:'num',d:'16384'}],
  hint:'对标 pgder：选文件即列出表名/schema/列结构/DDL；5.6/5.7 无 SDI 时改用②的手工列定义'},
 {id:'mprev',grp:'MySQL · 数据挖掘',name:'② 预览数据（选表直读）',kind:'sync',ep:'/api/mysql/scan',
  fields:[{n:'file',l:'.ibd 文件',t:'file'},
          {n:'DICT',l:'用内嵌 SDI 自动列（8.0+）',t:'check',d:'1'},
          {n:'COLS',l:'列定义（无 SDI 时）',t:'text',ph:'id:int4!,v:varchar(20)'},
          {n:'PK',l:'主键列数',t:'num',d:'1'},
          {n:'LIMIT',l:'预览行数',t:'num',d:'50'},
          {n:'ALL',l:'含已删行',t:'check'},
          {n:'RAW',l:'RAW=1 原始记录字节取证',t:'check'}],
  hint:'选好表直接读行：勾 DICT 零手工输入；无 SDI/无 COLS 时勾 RAW 输出 _hex/_text 原始证据，不推断类型'},
 {id:'mdig',grp:'MySQL · 数据挖掘',name:'③ 导出数据（整表抢救）',kind:'job',task:'mysql.recover',
  fields:[{n:'file',l:'.ibd 文件',t:'file'},
          {n:'mode',l:'模式',t:'sel',o:['unload','recover','scan','desc'],d:'unload'},
          {n:'DB',l:'库名'},{n:'TABLE',l:'表名（从①复制）'},
          {n:'COLS',l:'列定义（无 SDI 时）',t:'text',ph:'id:int4!,name:varchar(50)'},
          {n:'PK',l:'主键列数',t:'num',d:'1'},
          {n:'OUT',l:'输出文件',ph:'/tmp/t.sql'},
          {n:'RECOVER_DELETED',l:'含已删行',t:'check'},
          {n:'RECOVER_CORRUPT',l:'容忍坏页',t:'check'}],
  hint:'8.0 自动用内嵌 SDI 取列；unload=整表导出 SQL，recover=误删行抢救'},

 {id:'mcheck',grp:'MySQL · 高级',name:'InnoDB 坏页体检',kind:'job',task:'mysql.check',
  fields:[{n:'file',l:'.ibd 或数据目录',t:'file'},{n:'OUT',l:'报告输出'},
          {n:'PAGESIZE',l:'页大小',t:'num',d:'16384'}]},

 {id:'mscan',grp:'MySQL · 高级',name:'残页行数据抽取',kind:'job',task:'mysql.scan',
  fields:[{n:'file',l:'.ibd 文件',t:'file'},
          {n:'COLS',l:'列定义',t:'text',ph:'id:int4!,v:varchar(20)'},
          {n:'OUT',l:'输出 CSV'},{n:'ALL',l:'含已删行',t:'check'}]},

 {id:'mcarve',grp:'MySQL · 高级',name:'原始介质页雕刻',kind:'job',task:'mysql.carve',
  fields:[{n:'file',l:'镜像/设备/fd',t:'file'},
          {n:'COLS',l:'列定义',t:'text'},{n:'OUT',l:'输出目录'},
          {n:'STEP',l:'步长',t:'num',d:'512'}]},

 {id:'mflash',grp:'MySQL · binlog',name:'binlog 闪回 (myflash)',kind:'job',task:'mysql.flash',
  fields:[{n:'file',l:'binlog 文件',t:'file'},{n:'TABLE',l:'表名'},
          {n:'COLS',l:'列定义',t:'text'},{n:'OUT',l:'反向 SQL 输出'}],
  hint:'把 DELETE 反向生成 INSERT；需要先止血，避免 purge 回收'},

 {id:'mbinlog',grp:'MySQL · binlog',name:'binlog 事件查看',kind:'sync',ep:'/api/mysql/binlog',
  fields:[{n:'file',l:'binlog 文件',t:'file'},
          {n:'TYPE',l:'事件类型',t:'text',ph:'Query,Delete_rows'},
          {n:'TABLE',l:'表名'},{n:'LIMIT',l:'条数',t:'num',d:'50'}]},

 {id:'mfix',grp:'MySQL · 表空间',name:'修复页校验和',kind:'sync',ep:'/api/mysql/fix',
  fields:[{n:'file',l:'.ibd 文件',t:'file'},{n:'PAGE',l:'页号',t:'num'},
          {n:'force',l:'FORCE',t:'check'}],danger:true,
  hint:'仅重写校验和，不修复内容；内容真坏请用 mysql-recover'},

 {id:'mpitr',grp:'MySQL · binlog',name:'PITR 方案 (mypitr)',kind:'sync',ep:'/api/mysql/pitr',
  fields:[{n:'file',l:'binlog 文件',t:'file'},{n:'TABLE',l:'表名'},
          {n:'ACTION',l:'动作',t:'sel',o:['TRUNCATE','DROP']},
          {n:'BACKUP',l:'全备 SQL（无则给出降级方案）'},{n:'START',l:'起始坐标'}]},

 {id:'pgtables',grp:'PostgreSQL',name:'① 库表浏览（离线字典）',kind:'sync',ep:'/api/pg/tables',
   fields:[{n:'pgdata',l:'PGDATA 数据目录（不用启库）',t:'text',ph:'/var/lib/postgresql/data'},
           {n:'remote',l:'或 远端 SSH 拉取 user@host:/pgdata',ph:'root@10.0.0.5:22:/var/lib/postgresql/data'},
           {n:'SSHKEY',l:'SSH 私钥（可选）',ph:'/root/.ssh/id_rsa'},
           {n:'MAXMB',l:'单文件拉取上限 MB（0=默认）',t:'num'},
           {n:'db',l:'库名或 OID（留空取第一个）',ph:'nw 或 16384'}],
   hint:'对标 pgder：列出库+OID → 表+OID/filenode → 列名/类型/NOT NULL；填远端=SSH 只拉字典文件就地分析'},
 {id:'pgrecover',grp:'PostgreSQL',name:'② 数据挖掘（按表名/OID）',kind:'sync',ep:'/api/pg/recover',
   fields:[{n:'pgdata',l:'PGDATA（字典模式）',t:'text',ph:'/var/lib/postgresql/data'},
           {n:'remote',l:'或 远端 SSH user@host:/pgdata',ph:'root@10.0.0.5:/pgdata'},
           {n:'SSHKEY',l:'SSH 私钥（可选）'},
           {n:'MAXMB',l:'单文件拉取上限 MB（0=默认）',t:'num'},
           {n:'db',l:'库名或 OID',ph:'nw'},
           {n:'table',l:'表名 / schema.表名 / OID',ph:'t3 或 32768'},
           {n:'file',l:'堆文件（留空=按字典自动定位）',t:'file'},
           {n:'cols',l:'列定义（无字典时才填）',t:'text',ph:'id:int4,name:varchar(50),salary:numeric(8,2)'},
           {n:'STREAM',l:'流式导出到文件（大表/GB 级选这个，浏览器不卡）',ph:'/tmp/t_export.csv'},
           {n:'deleted',l:'含已删行',t:'check',d:'1'}],
   hint:'直接读数据：字典自动给列结构；远端模式只拉该表堆文件+TOAST（filenode.map+字典先拉），就地挖掘'},
 {id:'pgstream',grp:'PostgreSQL',name:'③ 大表流式导出（可中途停止）',kind:'job',task:'pg.stream',
   fields:[{n:'pgdata',l:'PGDATA（字典模式）',t:'text',ph:'/var/lib/postgresql/data'},
           {n:'remote',l:'或 远端 SSH user@host:/pgdata',ph:'root@10.0.0.5:/pgdata'},
           {n:'SSHKEY',l:'SSH 私钥（可选）'},
           {n:'MAXMB',l:'单文件拉取上限 MB（0=默认）',t:'num'},
           {n:'db',l:'库名或 OID',ph:'nw'},
           {n:'table',l:'表名 / schema.表名 / OID',ph:'big_t 或 32768'},
           {n:'file',l:'堆文件（留空=按字典自动定位）',t:'file'},
           {n:'cols',l:'列定义（无字典时才填）',t:'text',ph:'id:int4,name:varchar(50)'},
           {n:'STREAM',l:'输出文件',ph:'/tmp/big_t.csv'},
           {n:'deleted',l:'含已删行',t:'check',d:'1'}],
   hint:'对标 pgder 实时导出：边扫边写、内存恒定、可随时取消；远端模式先拉堆文件再流式导出'},
 {id:'pgwal',grp:'PostgreSQL',name:'WAL 日志解析 (pgwal)',kind:'sync',ep:'/api/pg/wal',
   fields:[{n:'file',l:'WAL 段文件（pg_wal/0*）',t:'file'},
           {n:'remote',l:'或 远端 SSH user@host:/pgdata（自动拉段）',ph:'root@10.0.0.5:/pgdata'},
           {n:'SSHKEY',l:'SSH 私钥（可选）'},
           {n:'MAXMB',l:'单文件拉取上限 MB（0=256）',t:'num'},
           {n:'cols',l:'列定义（提取行时）',t:'text',ph:'id:int4,name:varchar(50)'}],
   hint:'统计 INSERT/DELETE/UPDATE/TRUNCATE，可提取行数据；远端模式只拉指定的 WAL 段'},
 {id:'pgcarve',grp:'PostgreSQL',name:'页雕刻 (pgcarve)',kind:'sync',ep:'/api/pg/carve',
  fields:[{n:'file',l:'裸设备/孤立文件',t:'file'},
          {n:'cols',l:'列定义（留空=原始元组取证）',t:'text',ph:'id:int4,name:varchar(50)'},
          {n:'align',l:'对齐粒度',t:'num',d:'512'},
          {n:'out',l:'输出 CSV',d:'/tmp/pgcarved.csv'}],
  hint:'文件系统损坏时按页签名雕刻；不填列定义即输出 _hex/_text 原始证据，不猜测类型'},

 {id:'dmscan',grp:'达梦 DM',name:'① 数据文件诊断',kind:'sync',ep:'/api/dm/scan',
  fields:[{n:'file',l:'DM 数据文件（*.DBF）',t:'file'}],
  hint:'页大小自动探测（4/8/16/32K），统计数据页/LOB 页与行数（含已删）'},
 {id:'dmtables',grp:'达梦 DM',name:'② 表目录浏览（离线字典）',kind:'sync',ep:'/api/dm/tables',
  fields:[{n:'file',l:'SYSTEM.DBF（DM 系统表空间）',t:'file'}],
  hint:'对标 pgder：从 SYSTEM 文件离线解析 SYSOBJECTS/SYSCOLUMNS → 表名+列名+类型，拿表名去③挖掘'},
 {id:'dmrecover',grp:'达梦 DM',name:'③ 数据挖掘（按表名）',kind:'sync',ep:'/api/dm/recover',
  fields:[{n:'file',l:'表所在数据文件',t:'file'},
          {n:'dict_file',l:'SYSTEM.DBF（离线字典，自动取列）',t:'file'},
          {n:'table',l:'表名（从②复制）'},
          {n:'cols',l:'列定义（无字典时）',t:'text',ph:'id:int4,name:varchar,salary:float8'},
          {n:'format',l:'格式',t:'sel',o:['csv','sql'],d:'csv'},
          {n:'AUTO',l:'AUTO=1 按段自动归属字典表',t:'check'},
          {n:'LAYOUT',l:'行布局（留空=real）',t:'sel',o:['','real','dmdul'],d:''},
          {n:'CHARSET',l:'库字符集',t:'sel',o:['','gbk','utf8'],d:''}],
  hint:'选表直接读行：给 SYSTEM.DBF 即免手工列；勾 AUTO 按段自动归属表并给置信度（与 CLI dmrecover 同一路径）'},
 {id:'kbdiagnose',grp:'金仓 KingBase',name:'① 目录诊断',kind:'sync',ep:'/api/kb/diagnose',
  fields:[{n:'pgdata',l:'KingBase 数据目录',t:'text',ph:'/opt/Kingbase/ES/V9/data'}],
  hint:'KingBase V6-V9 = PG 内核衍生，自动识别引擎与版本（V9 内核 PG12，sys_* 命名自动适配）'},
 {id:'kbtables',grp:'金仓 KingBase',name:'② 表目录浏览（离线字典）',kind:'sync',ep:'/api/kb/tables',
  fields:[{n:'pgdata',l:'KingBase 数据目录（不用启库）',t:'text',ph:'/opt/Kingbase/ES/V9/data'},
          {n:'db',l:'库名或 OID（留空=第一个用户库）'}],
  hint:'对标 pgder：列出库+OID → 表+OID/filenode → 列名/类型；停库后对数据目录副本执行'},
 {id:'kbrecover',grp:'金仓 KingBase',name:'③ 数据挖掘（按表名/OID）',kind:'sync',ep:'/api/kb/recover',
  fields:[{n:'pgdata',l:'KingBase 数据目录（字典模式）',t:'text'},
          {n:'db',l:'库名或 OID',ph:'test'},
          {n:'table',l:'表名 / schema.表名 / OID',t:'text',ph:'kb_recov'},
          {n:'file',l:'堆文件（留空=按字典自动定位）',t:'file'},
          {n:'cols',l:'列定义（无字典时）',t:'text',ph:'id:int4,name:varchar(50),amount:numeric(10,2)'},
          {n:'STREAM',l:'流式导出到文件（大表选这个）',ph:'/tmp/kb_out.csv'},
          {n:'deleted',l:'含已删行',t:'check',d:'1'}],
  hint:'死元组恢复 + TOAST 重组（复用 PG 引擎，sys_* 目录自动适配）；结果区直接显示行数据'},
 {id:'kbstream',grp:'金仓 KingBase',name:'④ 大表流式导出（可中途停止）',kind:'job',task:'pg.stream',
  fields:[{n:'pgdata',l:'KingBase 数据目录（字典模式）',t:'text'},
          {n:'db',l:'库名或 OID'},
          {n:'table',l:'表名 / schema.表名 / OID'},
          {n:'file',l:'堆文件（留空=按字典自动定位）',t:'file'},
          {n:'STREAM',l:'输出文件',ph:'/tmp/kb_big.csv'},
          {n:'deleted',l:'含已删行',t:'check',d:'1'}],
  hint:'边扫边写、内存恒定；任务可随时取消，已导出的行保留在输出文件中'},
 {id:'kbwal',grp:'金仓 KingBase',name:'WAL 解析 (kbwal)',kind:'sync',ep:'/api/pg/wal',
  fields:[{n:'file',l:'WAL 段文件（sys_wal/0*）',t:'file'},
          {n:'cols',l:'列定义（提取行时）',t:'text'}],
  hint:'统计与行提取；V9 的 WAL 目录为 sys_wal/'},

/* ---- 恢复调度：以业务动作命名，不再暴露「双入口 · v2.2k」内部术语。
   能力对照表 / 一致性自检 / 通用命令台只在底层保留：
   /api/dual* 与 aidbm dual list | aidbm admin parity ---- */
{id:'odir',grp:'恢复调度',name:'数据文件目录盘点',kind:'sync',ep:'/api/info',
 fields:[{n:'file',l:'镜像/数据文件目录',t:'file'}],
 hint:'没有 SYSTEM 字典时的第一步：按 kcvfh 文件头识别数据文件，不按扩展名过滤；传单个文件则显示文件头信息'},
{id:'recoverany',grp:'恢复调度',name:'自动探测并规划恢复',kind:'sync',ep:'/api/recover-any',
 fields:[{n:'TARGET',l:'目标',ph:'/path/users01.dbf 或 oracle://user:pwd@host:1521/sid'},
         {n:'SCENARIO',l:'场景',t:'sel',o:['delete','truncate','drop','corrupt','whole_db','fs_undelete','raw_carve'],d:'delete'},
         {n:'PROBE_ONLY',l:'只探测不执行',t:'check',d:'1'},
         {n:'CONFIRM',l:'实际执行需勾确认（CONFIRM=1）',t:'check'},
         {n:'OUTDIR',l:'输出目录',ph:'recovered'},
         {n:'COLS',l:'列定义',t:'text'},
         {n:'TABLE',l:'在线表名'}],danger:true,
 hint:'自动探测在线/离线/远程并规划恢复路径；只探测不写任何文件。取消「只探测」后必须同时勾确认'},
{id:'oworkflow',grp:'恢复调度',name:'Oracle 无字典直挖导出',kind:'sync',ep:'/api/oracle/workflow',
 fields:[{n:'file',l:'业务数据文件',t:'file'},
         {n:'OBJ',l:'data_object_id（精确挖单段）'},
         {n:'ALL',l:'ALL=1 全块扫描（无 OBJ 时）',t:'check'},
         {n:'DDL',l:'DDL 文件或 CREATE TABLE 文本'},
         {n:'DDLS',l:'多个 DDL（逗号分隔，用于表名匹配）'},
         {n:'COLS',l:'手写列名',ph:'ID,NAME'},
         {n:'CHARSET',l:'强制字符集（VARCHAR2/CHAR）',t:'sel',o:['','ZHS16GBK','AL32UTF8','UTF8','GBK','GB18030','LATIN1'],d:''},
         {n:'NCHARSET',l:'国家字符集（NCHAR/NVARCHAR2）',t:'sel',o:['','AL16UTF16','AL32UTF8','UTF8'],d:''},
         {n:'INFER',l:'INFER=1 无 DDL 时按原始字节推断列类型',t:'check'},
         {n:'BLOBMAX',l:'BLOB hex 截断字节',t:'num'},
         {n:'SEGMENTS',l:'登记全部段与样本',t:'check'},
         {n:'MATCH',l:'按列数建议表名',t:'check'},
         {n:'PREVIEW',l:'纯预览（不写盘）',t:'check'},
         {n:'PREVIEWLIMIT',l:'预览采样行数（默认 20）',t:'num'},
         {n:'FORMAT',l:'导出格式',t:'sel',o:['csv','sqlldr','json','txt'],d:'csv'},
         {n:'LIMIT',l:'行数上限',t:'num'},
         {n:'OUTPUT',l:'输出文件'}],
 hint:'DDL= 还原列名/类型；无 DDL 时 INFER=1 按原始字节推断类型并给置信度；CHARSET= 与 NCHARSET= 分别管数据库/国家字符集；SEGMENTS=1 登记段、MATCH=1 按列数+类型形状建议表名、PREVIEW=1 不写盘；csv/sqlldr/json/txt 四格式'},
];

/* ============================ nav ============================ */
const GRP_ENG={'恢复调度':'FLOW','Oracle · 诊断':'ORA','Oracle · 修复':'ORA','Oracle · 数据挖掘':'ORA','Oracle · 数据抢救（高级）':'ORA','Oracle · 磁盘/勒索':'ORA','MySQL · 数据挖掘':'MY','MySQL · 表空间':'MY','MySQL · 高级':'MY','MySQL · binlog':'MY','Linux · 文件系统':'FS','PostgreSQL':'PG','达梦 DM':'DM','金仓 KingBase':'KB','在线纳管':'LIVE'};

/* two-level navigation: top-level categories, collapsible sub-menus */
const ICONS={
  home:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  ora:'<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  my:'<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  pg:'<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  dm:'<path d="M12 2l8 4v6c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6l8-4z"/>',
  kb:'<path d="M12 2l8 4v6c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6l8-4z"/>',
  fs:'<path d="M4 17l6-5-6-5"/><path d="M12 19h8"/>',
  sys:'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.55-1 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.87.34h0a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55h0a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87v0a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.55 1z"/>',
  aud:'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h8"/>',
};
function ico(n){return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'+ICONS[n]+'</svg>';}
const CHEV='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 9l6 6 6-6"/></svg>';

const NAV=[
  {n:'总览',key:'ov',icon:'home',items:['home','jobs','recoveries']},
  {n:'Oracle',key:'ora',icon:'ora',eng:'ORA',grps:['Oracle · 诊断','Oracle · 修复','Oracle · 数据抢救','Oracle · 磁盘/勒索']},
  {n:'MySQL',key:'my',icon:'my',eng:'MY',grps:['MySQL · 表空间','MySQL · binlog']},
  {n:'PostgreSQL',key:'pg',icon:'pg',eng:'PG',grps:['PostgreSQL']},
  {n:'达梦 DM',key:'dm',icon:'dm',eng:'DM',grps:['达梦 DM']},
  {n:'金仓 KingBase',key:'kb',icon:'kb',eng:'KB',grps:['金仓 KingBase']},
  {n:'文件恢复',key:'fs',icon:'fs',eng:'FS',grps:['Linux · 文件系统']},
  {n:'恢复调度',key:'flow',icon:'sys',eng:'FLOW',items:['odir','recoverany','oworkflow']},
  {n:'系统管理',key:'sys',icon:'sys',items:['live','activate']},
  {n:'日志审计',key:'aud',icon:'aud',items:['audit']},
];
state.navOpen={ov:true};

function navGroupOf(panelId){
  for(const g of NAV){
    const ids=g.items||[];
    const inGrps=(g.grps||[]).some(gn=>PANELS.some(p=>p.grp===gn&&p.id===panelId));
    if(ids.includes(panelId)||inGrps)return g.key;
  }
  return 'ov';
}

function toggleNav(key){
  state.navOpen[key]=!state.navOpen[key];
  renderNav();
}

function renderNav(){
  let h='';
  for(const g of NAV){
    const pids=g.items||[];
    const grpPanels=(g.grps||[]).map(gn=>PANELS.filter(p=>p.grp===gn));
    const allIds=pids.concat(...grpPanels.map(a=>a.map(p=>p.id)));
    const contains=allIds.includes(state.panel);
    const open=state.navOpen[g.key]===undefined?contains:state.navOpen[g.key];
    h+='<div class="nav-grp'+(open?'':' closed')+'">';
    h+='<div class="nav-top" data-g="'+g.key+'">'+ico(g.icon||'home')+'<span>'+esc(g.n)+'</span>'+
       (g.eng?'<span class="eng">'+g.eng+'</span>':'')+
       '<span class="caret'+(open?'':' closed')+'">'+CHEV+'</span></div>';
    h+='<div class="nav-sub">';
    if(g.items){
      pids.forEach(pid=>{
        const p=PANELS.find(x=>x.id===pid);
        if(p)h+='<a href="#'+p.id+'" class="itm'+(state.panel===p.id?' on':'')+'" data-p="'+p.id+'">'+esc(p.name)+'</a>';
      });
    }else{
      (g.grps||[]).forEach(gn=>{
        const panels=PANELS.filter(p=>p.grp===gn);
        if(g.grps.length>1)h+='<div class="nav-mini">'+esc(gn.split(' · ')[1]||gn)+'</div>';
        panels.forEach(p=>{
          h+='<a href="#'+p.id+'" class="itm'+(state.panel===p.id?' on':'')+'" data-p="'+p.id+'">'+esc(p.name)+'</a>';
        });
      });
    }
    h+='</div></div>';
  }
  $('#nav').innerHTML=h;
  $('#nav').querySelectorAll('.nav-top').forEach(el=>{
    el.onclick=()=>toggleNav(el.dataset.g);
  });
  $('#nav').querySelectorAll('a.itm').forEach(a=>{
    a.onclick=(e)=>{e.preventDefault();go(a.dataset.p);};
  });
}

/* ============================ render ============================ */
function go(id){
  state.panel=id;
  state.navOpen[navGroupOf(id)]=true;
  renderNav();
  const p=PANELS.find(x=>x.id===id)||PANELS[0];
  if(p.kind==='custom'){ if(id==='home')return renderHome(); if(id==='live')return renderLive(); if(id==='activate')return renderActivate(); if(id==='audit')return renderAudit(); if(id==='recoveries')return renderRecoveries(); return renderJobs(); }
  renderPanel(p);
}

function renderPanel(p){
  let h='<h2>'+esc(p.name)+'</h2><div class="sub">'+esc(p.hint||'')+'</div>';
  h+='<div class="card"><div class="fields">';
  p.fields.forEach(f=>{
    const id='f_'+f.n;
    h+='<div class="f"><label>'+esc(f.l)+(f.t==='file'?'（留空用顶部全局文件）':'')+'</label>';
    if(f.t==='sel'){
      h+='<select id="'+id+'">'+f.o.map(o=>'<option value="'+esc(o)+'"'+(o===(f.d||'')?' selected':'')+'>'+esc(o||'(默认)')+'</option>').join('')+'</select>';
    }else if(f.t==='check'){
      h+='<div class="chk"><input type="checkbox" id="'+id+'"'+(f.d?' checked':'')+'><span>是</span></div>';
    }else if(f.t==='num'){
      h+='<input type="number" id="'+id+'" value="'+esc(f.d||'')+'">';
    }else{
      h+='<input id="'+id+'" placeholder="'+esc(f.ph||'')+'" value="'+esc(f.d||'')+'">';
    }
    h+='</div>';
  });
  h+='</div><div class="row"><button class="primary" id="run">执行</button>'+
     '<button id="clr">清空结果</button>'+
     (p.kind==='job'?'<span class="hint">长任务：提交后到「任务中心」看进度</span>':'')+
     '</div></div>';
  h+='<div class="card" id="out" style="display:none"><h3>结果</h3><div id="outb"></div></div>';
  $('#view').innerHTML=h;

  $('#clr').onclick=()=>{$('#out').style.display='none'};
  $('#run').onclick=()=>{
    const data={};
    p.fields.forEach(f=>{
      const el=document.getElementById('f_'+f.n);
      if(!el)return;
      let v = f.t==='check' ? (el.checked?'1':'') : el.value;
      if(f.t==='file' && !v) v = gfile();
      data[f.n]=v;
    });
    if(p.id==='diskpreview') state.diskInput=Object.assign({},data);
    if(p.kind==='job'){
      submitJob(p,data);
    }else{
      const run=()=>runSync(p,data);
      if(p.danger) confirmBox('确认执行','该操作会写入目标文件，请先确认已备份/使用了副本。','确认执行',run);
      else run();
    }
  };
}

async function runSync(p,data){
  $('#out').style.display='block';
  $('#outb').innerHTML='<span class="hint">执行中…</span>';
  let res;
  try{ res=await api(p.ep,data); }
  catch(e){ $('#outb').innerHTML='<span class="err">请求失败：'+esc(e)+'</span>';return; }
  if(!res.ok){
    $('#outb').innerHTML='<span class="err">'+esc(res.message||'error')+'</span>'+
      '<pre>'+esc(JSON.stringify(res,null,2))+'</pre>';
    toast('执行失败：'+res.message,'err');
    return;
  }
  $('#outb').innerHTML=renderData(p.id,res.data);
  toast('执行完成');
}

async function submitJob(p,data){
  const payload={task:p.task};
  for(const k in data) payload[k]=data[k];
  let res;
  try{ res=await api('/api/job/submit',payload); }
  catch(e){ toast('提交失败：'+e,'err');return; }
  if(!res.ok){ toast('提交失败：'+res.message,'err');return; }
  toast('已提交任务：'+p.name+'（到任务中心查看进度）');
  state.jobs.unshift(res.data.id);
  go('jobs');
}

/* --------- result renderers --------- */

function diskUseSelection(){
  const ids=Array.from(document.querySelectorAll('.disk-choice:checked')).map(el=>el.value);
  if(!ids.length){toast('请先选择候选文件');return;}
  const data=Object.assign({},state.diskInput||{}, {IDS:ids.join(',')});
  go('diskrecover');
  setTimeout(()=>{for(const k in data){const el=document.getElementById('f_'+k);if(el){if(el.type==='checkbox')el.checked=data[k]==='1';else el.value=data[k];}}},0);
}
function renderDiskRecovery(d){
  let h='<div class="hint">状态 '+esc(d.status||d.scheme||'')+' · 已恢复 '+esc(d.recovered_count||0)+
        ' · 失败 '+esc(d.failed_count||0)+'</div>';
  if(d.error)h+='<pre>'+esc(d.error)+'</pre>';
  if(d.partitions){
    h+='<table><tr><th>ID</th><th>文件系统</th><th>字节偏移</th><th>字节长度</th><th>名称</th></tr>';
    for(const p of d.partitions)h+='<tr><td>'+esc(p.id)+'</td><td>'+esc(p.filesystem)+'</td><td>'+esc(p.offset)+'</td><td>'+esc(p.length)+'</td><td>'+esc(p.name||'')+'</td></tr>';
    h+='</table><pre>'+esc(JSON.stringify(d.warnings||[],null,2))+'</pre>';
  }
  if(d.results){
    const preview=d.mode==='preview';
    h+='<table><tr><th>选择</th><th>ID</th><th>原名</th><th>大小</th><th>导出/状态</th><th>SHA-256</th><th>错误</th></tr>';
    for(const r of d.results){
      h+='<tr><td>'+(preview&&!r.error?'<input class="disk-choice" type="checkbox" value="'+esc(r.id)+'">':'')+
         '</td><td>'+esc(r.id||'')+'</td><td>'+esc(r.name||'未知名称')+'</td><td>'+esc(r.size||0)+
         '</td><td>'+esc(r.output||(r.recovered?'已恢复':r.verified?'复验通过':''))+
         '</td><td>'+esc(r.sha256||'')+'</td><td>'+esc(r.error||'')+'</td></tr>';
    }
    h+='</table>';
    if(preview)h+='<button onclick="diskUseSelection()">恢复勾选文件</button>';
  }
  if(d.report_path)h+='<pre>报告 '+esc(d.report_path)+'</pre>';
  if(d.risks)h+='<ul>'+d.risks.map(r=>'<li>'+esc(r)+'</li>').join('')+'</ul>';
  return h;
}

function renderData(pid,d){
  if(d==null) return '<span class="hint">无数据</span>';
  if(d.scheme || d.report_path || d.partition_table || d.status==='verified' || d.status==='unverified') return renderDiskRecovery(d);
  // carve / recovery result lists
  if(Array.isArray(d.results)) return tableResults(d.results,d.outdir);
  if(Array.isArray(d.types)) return tableTypes(d.types);
  if(pid==='info') return renderLoad(d);
  if(pid==='dbv'&&d.stats) return renderDbv(d.stats);
  if(pid==='llsof'&&Array.isArray(d.results)) return tableLsof(d.results);
  if(Array.isArray(d.capabilities)) return tableDual(d.capabilities,d.parity);
  if(typeof d.inventory==='string') return '<pre>'+esc(d.inventory)+'</pre>';
  if(d.output) return '<pre>'+esc(d.output)+'</pre>';
  return '<pre>'+esc(JSON.stringify(d,null,2))+'</pre>';
}
function dualFilter(q){
  q=(q||'').toLowerCase().trim();
  document.querySelectorAll('#dual_table tr[data-s]').forEach(tr=>{
    tr.style.display=(!q||tr.getAttribute('data-s').indexOf(q)>=0)?'':'none';
  });
}
function tableDual(caps,parity){
  let h='<div class="hint" style="margin-bottom:8px">'+
        esc((parity&&parity.total)||caps.length)+' 项能力 · 一致性 '+
        esc(parity&&parity.ok?'OK':'INCOMPLETE')+
        ' · 写类 '+esc((parity&&parity.dangerous)||0)+' 项需 CONFIRM=1</div>';
  h+='<div class="f" style="max-width:360px;margin-bottom:8px"><label>过滤（id / CLI / Web / 引擎）</label>'+
     '<input id="dual_filter" oninput="dualFilter(this.value)" placeholder="oracle / unload / pg"></div>';
  h+='<table id="dual_table"><tr><th>能力 id</th><th>引擎</th><th>CLI</th><th>Web</th><th>写操作</th><th>执行函数</th></tr>';
  caps.forEach(c=>{
    const s=(c.id+' '+c.engine+' '+c.cli+' '+c.web+' '+(c.func||'')).toLowerCase();
    h+='<tr data-s="'+esc(s)+'"><td>'+esc(c.id)+'</td><td>'+esc(c.engine)+'</td><td>'+
       esc(c.cli)+'</td><td>'+esc(c.web)+'</td><td>'+
       (c.danger?'<span class="warn">需 CONFIRM=1</span>':'只读')+'</td><td>'+
       esc(c.func||'')+'</td></tr>';
  });
  return h+'</table>';
}
function tableResults(rows,outdir){
  if(!rows.length) return '<span class="hint">没有找到可恢复的文件（数据可能已被覆盖）</span>';
  let h='<div class="hint" style="margin-bottom:8px">输出目录：'+esc(outdir||'-')+'，共 '+rows.length+' 个</div>';
  h+='<table><tr><th>类型</th><th>大小</th><th>置信度</th><th>段数</th><th>碎片</th><th>输出</th></tr>';
  rows.forEach(r=>{
    h+='<tr><td>'+esc(r.type)+'</td><td>'+esc(r.size)+'</td>'+
       '<td>'+esc(r.confidence!=null?r.confidence:'-')+'</td>'+
       '<td>'+esc(r.segments||1)+'</td>'+
       '<td>'+(r.fragmented?'<span class="warn">是</span>':'否')+'</td>'+
       '<td title="'+esc(r.output||'')+'">'+esc(r.output||'-')+'</td></tr>';
  });
  return h+'</table>';
}
function tableTypes(rows){
  let h='<table><tr><th>类型</th><th>扩展名</th><th>定长方式</th></tr>';
  rows.forEach(r=>{h+='<tr><td>'+esc(r.name)+'</td><td>'+esc(r.ext)+'</td><td>'+esc(r.size_by)+'</td></tr>'});
  return h+'</table>';
}
function tableLsof(rows){
  if(!rows.length) return '<span class="hint">未找到已删除但仍被持有的文件</span>';
  let h='<table><tr><th>PID</th><th>FD</th><th>大小</th><th>路径</th></tr>';
  rows.forEach(r=>{h+='<tr><td>'+esc(r.pid)+'</td><td>'+esc(r.fd)+'</td><td>'+esc(r.size)+'</td><td>'+esc(r.name||r.path||'')+'</td></tr>'});
  return h+'</table>';
}
function renderLoad(d){
  let h='<div class="kv">';
  h+='<div>文件</div><div>'+esc(d.file)+'</div>';
  h+='<div>块大小 / 端序</div><div>'+esc(d.bsz)+' / '+esc(d.endian)+'</div>';
  h+='<div>总块数</div><div>'+esc(d.blocks)+'</div>';
  h+='<div>文件头有效</div><div>'+(d.header_valid?'<span class="ok">是</span>':'<span class="err">否</span>')+'</div>';
  h+='</div>';
  if(d.hint) h+='<div class="warn" style="margin-top:8px">'+esc(d.hint)+'</div>';
  if(d.header){
    h+='<h3 style="margin-top:14px">文件头 (block 1)</h3><div class="kv">';
    for(const k in d.header){
      if(d.header[k]==null||d.header[k]==='')continue;
      h+='<div>'+esc(k)+'</div><div>'+esc(d.header[k])+'</div>';
    }
    h+='</div>';
  }
  if(d.block){
    h+='<h3 style="margin-top:14px">块 '+esc(d.block.block)+'</h3><div class="kv">';
    for(const k in d.block){
      if(k==='block')continue;
      let v=d.block[k];
      if(k==='tailchk_ok'||k==='checksum_ok') v=v?'<span class="ok">OK</span>':'<span class="err">ERR</span>';
      h+='<div>'+esc(k)+'</div><div>'+v+'</div>';
    }
    h+='</div>';
  }
  if(d.hex&&d.hex.length) h+='<h3 style="margin-top:14px">Hexdump</h3><pre>'+esc(d.hex.join('\n'))+'</pre>';
  return h;
}
function renderDbv(s){
  const row=(k,l)=>'<div class="stat"><b class="'+(s[k]?'err':'ok')+'">'+esc(s[k])+'</b><span>'+l+'</span></div>';
  return '<div class="grid g3">'+
    row('tailchk','tailchk 错误')+row('checksum','checksum 错误')+
    row('rdba','RDBA 错误')+row('soft','soft corrupted')+'</div>';
}

/* ============================ home ============================ */
function renderHome(){
  const counts={};
  PANELS.forEach(p=>{counts[p.grp]=(counts[p.grp]||0)+1});
  let h='<h2>工作台</h2><div class="sub">Oracle · MySQL · PostgreSQL · 达梦 · 金仓 · Linux 文件系统 —— 零备份 · 在线纳管 / 离线抢救 · 事后投送</div>';
  h+='<div class="card term-card"><div class="term"><div class="term-bar"><span class="dot r"></span><span class="dot y"></span><span class="dot g"></span><span class="term-t">aidbm@incident:~ — multi-engine recovery console</span></div><pre class="term-body">$ obf dbv /evidence/ORCL/users01.dbf.copy\ntailchk err: 0  checksum err: 0  rdba err: 0  soft corrupted: 0\n<span class="ok">► all blocks healthy — ready for unload</span>\n$ obf unload block /evidence/ORCL/users01.dbf.copy 174 DELETED=yes\nunloaded 15 row(s) + 5 deleted recovered <span class="ok">✓</span>\n$ <span class="caret">▋</span></pre></div></div>';
  h+='<div class="card"><h3>事故现场标准流程</h3>'+
     '<div class="grid g3">'+
     '<div class="stat"><b>1</b><span>止血：冻结故障盘为只读</span></div>'+
     '<div class="stat"><b>2</b><span>镜像：把证据做到另一块盘</span></div>'+
     '<div class="stat"><b>3</b><span>恢复：针对镜像扫描/雕刻/卸载</span></div>'+
     '</div>'+
     '<div class="row"><button class="primary" onclick="go(\'lro\')">① 冻结为只读</button>'+
     '<button onclick="go(\'limage\')">② 制作证据镜像</button>'+
     '<button onclick="go(\'lcarve\')">③ 文件雕刻恢复</button>'+
     '<button onclick="go(\'live\')">在线纳管</button></div>'+
     '<div class="hint" style="margin-top:10px">铁律：工具与输出都放在外部介质，绝不放在故障盘上；输出目录若落在故障盘会覆盖尚未抢救的数据。</div>'+
     '</div>';
  h+='<div class="card"><h3>能力总览</h3><div class="grid g3">';
  for(const g in counts){
    if(g==='总览')continue;
    h+='<div class="stat"><b>'+counts[g]+'</b><span>'+esc(g)+'</span></div>';
  }
  h+='</div></div>';
  h+='<div class="card"><h3>恢复路径速查</h3>'+
     '<table><tr><th>故障</th><th>推荐命令</th></tr>'+
     '<tr><td>Oracle 坏块</td><td>dbv → repair block</td></tr>'+
     '<tr><td>文件头损坏 / 勒索</td><td>rebuildhdr（AUTO 推断）→ unload</td></tr>'+
     '<tr><td>误 DELETE</td><td>unload DELETED=yes</td></tr>'+
     '<tr><td>TRUNCATE</td><td>extent scan → unload segment</td></tr>'+
     '<tr><td>数据文件被 rm</td><td>linux-recover carve / scan</td></tr>'+
     '<tr><td>MySQL 误删（无备份）</td><td>mysql-recover RECOVER_DELETED=1</td></tr>'+
     '<tr><td>MySQL 坏页</td><td>mycheck → mysql-recover RECOVER_CORRUPT=1</td></tr>'+
     '<tr><td>MySQL 有 binlog</td><td>myflash 闪回</td></tr>'+
     '</table></div>';
  h+='<div class="card"><h3>最近恢复记录</h3><div id="home_rec"><span class="hint">加载中…</span></div>'+
     '<div class="row" style="margin-top:10px"><button onclick="go(\'recoveries\')">查看全部恢复台账</button></div></div>';
  $('#view').innerHTML=h;
  loadHomeRec();
}

/* ============================ recovery ledger ============================ */
/* 每次成功恢复的可追溯明细：源文件 / 输出文件(大小·行数·MD5) / 行数 / 参数 */
function fmtBytes(n){
  n=Number(n)||0;
  if(n<1024)return n+' B';
  if(n<1048576)return (n/1024).toFixed(1)+' KB';
  if(n<1073741824)return (n/1048576).toFixed(1)+' MB';
  return (n/1073741824).toFixed(2)+' GB';
}
let rcLast=[];
async function renderRecoveries(){
  let h='<h2>恢复记录</h2><div class="sub">平台成功恢复的数据逐笔留痕 —— 源文件 · 输出文件(大小 / 行数 / MD5) · 引擎 / 动作 · 库表 · 恢复行数 · 参数 · 耗时 · 记录 ID · 任务 ID</div>';
  h+='<div class="card"><div class="grid g3" id="rc_sum"><span class="hint">加载中…</span></div></div>';
  h+='<div class="card"><div class="row" style="margin-top:0">'+
     '<select id="rc_engine" style="width:auto"><option value="">全部引擎</option><option value="oracle">Oracle</option><option value="mysql">MySQL</option><option value="pg">PostgreSQL</option><option value="kingbase">金仓</option><option value="dm">达梦</option><option value="fs">文件系统</option><option value="mixed">混合调度</option></select>'+
     '<select id="rc_status" style="width:auto"><option value="">全部状态</option><option value="success">成功</option><option value="preview">仅预览（未落盘）</option></select>'+
     '<input id="rc_action" placeholder="按动作过滤，如 unload / workflow" style="width:auto;min-width:210px">'+
     '<button class="primary" onclick="loadRecoveries()">刷新</button>'+
     '<button onclick="exportRecoveries()">导出 JSON</button>'+
     '<span class="hint" id="rc_path"></span></div></div>';
  h+='<div class="card"><div id="rc_list"><span class="hint">加载中…</span></div></div>';
  $('#view').innerHTML=h;
  $('#rc_engine').onchange=loadRecoveries;
  $('#rc_status').onchange=loadRecoveries;
  await loadRecoveries();
}
async function loadRecoveries(){
  const box=document.getElementById('rc_list');
  if(!box)return;
  box.innerHTML='<span class="hint">加载中…</span>';
  const eng=document.getElementById('rc_engine').value;
  const st=document.getElementById('rc_status').value;
  const act=document.getElementById('rc_action').value.trim();
  const res=await api('/api/recoveries',{LIMIT:'200',ENGINE:eng,STATUS:st,ACTION:act}).catch(e=>null);
  if(!res||!res.ok){box.innerHTML='<span class="err">'+esc((res&&res.message)||'加载失败')+'</span>';return;}
  const s=res.data.summary||{};
  const sum=document.getElementById('rc_sum');
  if(sum)sum.innerHTML=
    '<div class="stat"><b>'+esc(s.total||0)+'</b><span>恢复记录（成功 '+esc(s.success||0)+'）</span></div>'+
    '<div class="stat"><b>'+esc(s.rows||0)+'</b><span>累计恢复行数</span></div>'+
    '<div class="stat"><b>'+esc(fmtBytes(s.bytes||0))+'</b><span>累计输出大小</span></div>';
  const p=document.getElementById('rc_path');
  if(p)p.textContent='台账：'+(res.data.ledger||'');
  rcLast=res.data.records||[];
  if(!rcLast.length){
    box.innerHTML='<span class="hint">暂无恢复记录。执行一次卸载 / 直挖 / 扫描并导出后，这里会列出源文件、输出文件、行数与校验值。</span>';
    return;
  }
  let t='<table><tr><th>时间</th><th>状态</th><th>引擎</th><th>动作</th><th>入口 / 任务</th><th>库 / 表</th><th>行数</th><th>输出文件 · MD5</th><th>明细</th></tr>';
  rcLast.forEach(r=>{
    const outs=r.outputs||[], o=outs[0]||{};
    const cls=r.status==='success'?'ok':'warn';
    t+='<tr><td>'+esc(r.ts)+'</td>'+
       '<td><span class="pill '+cls+'">'+esc(r.status)+'</span></td>'+
       '<td><span class="pill">'+esc(r.engine)+'</span></td>'+
       '<td>'+esc(r.action)+'</td>'+
       '<td>'+esc(r.origin)+(r.job_id?' <span class="hint">job '+esc(String(r.job_id).slice(0,8))+'</span>':'')+'</td>'+
       '<td>'+esc((r.db||'-')+' / '+(r.table||'-'))+'</td>'+
       '<td>'+(r.rows==null?'<span class="hint">-</span>':esc(r.rows))+'</td>'+
       '<td title="'+esc(o.path||'')+'">'+esc(shortPath(o.path))+
         (outs.length>1?' <span class="hint">+'+esc(outs.length-1)+' 个</span>':'')+
         '<br><span class="hint">'+esc(String(o.md5||o.head_md5||'-').slice(0,12))+' · '+esc(fmtBytes(o.size||0))+'</span></td>'+
       '<td><button onclick="showRecovery(\''+esc(r.id)+'\')">查看</button></td></tr>';
  });
  box.innerHTML=t+'</table>';
}
async function showRecovery(id){
  const res=await api('/api/recoveries',{ID:id}).catch(e=>null);
  if(!res||!res.ok){toast((res&&res.message)||'加载失败','err');return;}
  const r=res.data.record||{};
  let t='<h3>恢复明细 · '+esc(r.id)+'</h3>';
  t+='<div class="hint">'+esc(r.ts)+' · '+esc(r.engine)+' / '+esc(r.action)+' · '+esc(r.origin)+' · '+esc(r.status)+'</div>';
  t+='<div class="grid g3" style="margin:10px 0">'+
     '<div class="stat"><b>'+esc(r.rows==null?'-':r.rows)+'</b><span>恢复行数</span></div>'+
     '<div class="stat"><b>'+esc(fmtBytes(r.bytes||0))+'</b><span>输出字节</span></div>'+
     '<div class="stat"><b>'+esc(r.elapsed==null?'-':r.elapsed+'s')+'</b><span>耗时</span></div></div>';
  t+='<pre class="log" style="max-height:46vh;overflow:auto;white-space:pre-wrap">'+esc(res.data.manifest||'')+'</pre>';
  t+='<div class="row"><button onclick="closeMask()">关闭</button></div>';
  $('#modal').innerHTML=t;
  $('#mask').classList.add('on');
}
function exportRecoveries(){
  const blob=new Blob([JSON.stringify(rcLast,null,2)],{type:'application/json'});
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download='aidbm_recoveries_'+new Date().toISOString().slice(0,10)+'.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
async function loadHomeRec(){
  const box=document.getElementById('home_rec');
  if(!box)return;
  const res=await api('/api/recoveries',{LIMIT:'5'}).catch(e=>null);
  if(!res||!res.ok){box.innerHTML='<span class="hint">恢复台账暂不可用</span>';return;}
  const s=res.data.summary||{}, rs=res.data.records||[];
  if(!rs.length){
    box.innerHTML='<span class="hint">暂无恢复记录。每次成功恢复会自动登记源文件、输出文件、恢复行数与校验值。</span>';
    return;
  }
  let t='<div class="grid g3" style="margin-bottom:10px">'+
    '<div class="stat"><b>'+esc(s.total||0)+'</b><span>恢复记录</span></div>'+
    '<div class="stat"><b>'+esc(s.rows||0)+'</b><span>累计恢复行数</span></div>'+
    '<div class="stat"><b>'+esc(fmtBytes(s.bytes||0))+'</b><span>累计输出</span></div></div>';
  t+='<table><tr><th>时间</th><th>引擎 / 动作</th><th>行数</th><th>输出文件</th></tr>';
  rs.forEach(r=>{
    const o=(r.outputs||[])[0]||{};
    t+='<tr><td>'+esc(r.ts)+'</td><td>'+esc(r.engine)+' / '+esc(r.action)+'</td>'+
       '<td>'+(r.rows==null?'-':esc(r.rows))+'</td>'+
       '<td title="'+esc(o.path||'')+'">'+esc(shortPath(o.path))+'</td></tr>';
  });
  box.innerHTML=t+'</table>';
}

/* ============================ audit trail ============================ */
async function renderAudit(){
  let h='<h2>审计日志</h2><div class="sub">全部恢复/修复/危险操作的执行记录 —— 时间 · 用户 · 来源 · 动作 · 目标 · 结果（敏感参数已打码）</div>';
  h+='<div class="card"><div class="row" style="margin-top:0">'+
     '<select id="au_ok" style="width:auto"><option value="">全部结果</option><option value="1">仅成功</option><option value="0">仅失败</option></select>'+
     '<input id="au_action" placeholder="按动作过滤，如 /api/myflash、myflash" style="width:auto;min-width:220px">'+
     '<button class="primary" onclick="loadAudit()">刷新</button>'+
     '<span class="hint">持久化于 ~/.tianshu/audit.jsonl（Web 与 CLI 操作均记录）</span></div></div>';
  h+='<div class="card"><div id="au_list"><span class="hint">加载中…</span></div></div>';
  $('#view').innerHTML=h;
  $('#au_ok').onchange=loadAudit;
  await loadAudit();
}
async function loadAudit(){
  const box=document.getElementById('au_list');
  if(!box)return;
  box.innerHTML='<span class="hint">加载中…</span>';
  const okv=document.getElementById('au_ok').value;
  const act=document.getElementById('au_action').value.trim();
  const res=await api('/api/audit',{LIMIT:'200',OK:okv,ACTION:act}).catch(e=>null);
  if(!res||!res.ok){box.innerHTML='<span class="err">'+esc((res&&res.message)||'加载失败')+'</span>';return;}
  const rows=res.data.entries||[];
  if(!rows.length){box.innerHTML='<span class="hint">暂无记录。执行任意恢复/修复操作后这里会出现条目。</span>';return;}
  let t='<table><tr><th>时间</th><th>用户</th><th>来源</th><th>动作</th><th>目标</th><th>详情（库/表/行数）</th><th>参数</th><th>结果</th></tr>';
  rows.forEach(r=>{
    const st=r.ok?'<span class="ok">成功</span>':'<span class="err">失败</span>';
    const act=/repair|modify|copy|backup|fix|tailchk|checksum|myflash|myfix|rebuild|recover|scandev|fill|restore/.test(r.action)
      ?'<span class="warn">'+esc(r.action)+'</span>':esc(r.action);
    t+='<tr><td>'+esc(r.ts)+'</td><td>'+esc(r.user)+'</td><td><span class="pill">'+esc(r.source)+'</span></td>'+
       '<td>'+act+'</td><td title="'+esc(r.target||'')+'">'+esc(shortPath(r.target))+'</td>'+
       '<td title="'+esc(JSON.stringify(r.detail||{}))+'">'+fmtDetail(r.detail)+'</td>'+
       '<td title="'+esc(JSON.stringify(r.params||{}))+'"><span class="hint">'+esc(truncParams(r.params))+'</span></td>'+
       '<td>'+st+(r.message?' <span class="hint">'+esc(r.message)+'</span>':'')+'</td></tr>';
  });
  box.innerHTML=t+'</table>';
}
function shortPath(p){
  if(!p)return'-';
  return String(p).length>34?'…'+String(p).slice(-33):p;
}
function fmtDetail(d){
  if(!d||!Object.keys(d).length)return'<span class="hint">-</span>';
  const parts=[];
  if(d.databases)parts.push('库: '+(Array.isArray(d.databases)?d.databases.join(', '):d.databases));
  if(d.db!=null&&d.db!=='')parts.push('库: '+d.db);
  if(d.DB)parts.push('库: '+d.DB);
  if(d.table)parts.push('表: '+d.table);
  if(d.TABLE)parts.push('表: '+d.TABLE);
  if(d.pgdata)parts.push('PGDATA: '+shortPath(d.pgdata));
  if(d.live!=null||d.dead!=null)parts.push('恢复行数: 活'+(d.live||0)+' / 已删'+(d.dead||0)+(d.residual?' / 残留'+d.residual:''));
  if(d.rows!=null)parts.push('行数: '+d.rows);
  if(d.rows_total!=null)parts.push('总行数: '+d.rows_total);
  if(d.rows_salvaged!=null)parts.push('抢救行数: '+d.rows_salvaged);
  if(d.stats){const s=d.stats;const z=[];
    if(s.insert!=null)z.push('INS '+s.insert);
    if(s.delete!=null)z.push('DEL '+s.delete);
    if(s.update!=null)z.push('UPD '+s.update);
    if(s.truncate!=null)z.push('TRUNC '+s.truncate);
    if(s.records!=null)z.push('记录 '+s.records);
    if(z.length)parts.push('WAL: '+z.join(' '));}
  if(d.flash_insert!=null)parts.push('反向SQL: INS '+d.flash_insert+' / DEL '+d.flash_delete+' / UPD '+(d.flash_update||0));
  if(d.OUT)parts.push('输出: '+shortPath(d.OUT));
  if(!parts.length){const ks=Object.keys(d).slice(0,3);return'<span class="hint">'+esc(ks.map(k=>k+'='+(String(d[k]).length>20?String(d[k]).slice(0,20)+'…':d[k])).join(' '))+'</span>';}
  return '<span class="pill" style="white-space:normal">'+esc(parts.join(' · '))+'</span>';
}
function truncParams(p){
  if(!p)return'';
  const parts=Object.keys(p).slice(0,4).map(k=>k+'='+(String(p[k]).length>28?String(p[k]).slice(0,28)+'…':p[k]));
  return parts.join(' ')+(Object.keys(p).length>4?' …':'');
}

/* ============================ license ============================ */
async function renderActivate(){
  // 显式区分「接口不可用」与「未授权」：接口失败时旧代码静默显示 '?'，
  // 现场无法判断是旧版二进制、反代拦截还是硬件指纹读取失败。
  const r=await apiGetStatus('/api/license');
  const lic=r.json;
  const d=(lic&&lic.ok&&lic.data)?lic.data:{machine_code:'',licensed:false,reason:''};
  let err='';
  if(r.status!==200)err='接口 /api/license 返回 HTTP '+r.status+'（旧版二进制或反向代理拦截）';
  else if(!lic)err='接口 /api/license 返回了非 JSON 内容';
  else if(!lic.ok)err='接口 /api/license 返回失败：'+(lic.message||'未知错误');
  else if(!d.machine_code)err='未取到机器码，请在服务器执行 aidbm machineid';
  let h='<h2>激活授权</h2><div class="sub">授权与机器绑定（RSA 离线验证）—— 把机器码发给供应商换取授权码</div>';
  h+='<div class="card"><h3>本机机器码</h3>'+
     '<div class="row" style="margin-top:0"><code class="badge" style="font-size:15px;letter-spacing:.06em" id="mc_code">'+esc(d.machine_code||'?')+'</code>'+
     '<button onclick="copyMC()">复制</button></div>'+
     (err?'<div class="hint" style="margin-top:8px;color:#c0392b">'+esc(err)+'</div>':'')+
     '<div class="hint" style="margin-top:8px">授权码与该机器码唯一绑定：换机器 / 重装系统导致机器码变化时需要重新授权。</div></div>';
  if(d.licensed){
    h+='<div class="card"><h3>当前授权</h3><div class="kv">'+
       '<div>状态</div><div><span class="ok">已授权</span></div>'+
       '<div>客户</div><div>'+esc(d.licensee||'-')+'</div>'+
       '<div>到期</div><div>'+esc(d.expiry||'永久')+'</div>'+
       '<div>特性</div><div>'+esc((d.features||[]).join(', ')||'-')+'</div>'+
       '<div>授权文件</div><div>'+esc(d.path||'')+'</div>'+
       '</div><div class="row"><button class="danger" onclick="deactivateLic()">取消授权</button></div></div>';
  }
  h+='<div class="card"><h3>'+(d.licensed?'更换授权码':'输入授权码')+'</h3>'+
     '<div class="f"><label>授权码（PHOENIX1.xxxx.xxxx）</label>'+
     '<textarea id="lic_key" rows="4" style="width:100%" placeholder="向供应商提供上方机器码后获得"></textarea></div>'+
     (d.licensed?'':'<div class="hint" style="margin-top:6px">当前状态：<span class="err">'+esc(d.reason||'未激活')+'</span></div>')+
     '<div class="row"><button class="primary" onclick="activateLic()">激活</button></div></div>';
  $('#view').innerHTML=h;
}
function copyMC(){
  const el=document.getElementById('mc_code');
  const t=el.textContent;
  const manual=()=>{
    // 用 IP:端口 直连（非安全上下文）时 navigator.clipboard 不可用，
    // 用 execCommand 兜底并把文本选中，用户 Ctrl+C 即可。
    try{
      const rng=document.createRange();rng.selectNodeContents(el);
      const sel=window.getSelection();sel.removeAllRanges();sel.addRange(rng);
      if(document.execCommand('copy')){toast('已复制机器码');return;}
    }catch(e){}
    toast('已选中，请按 Ctrl+C 复制','err');
  };
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(t).then(()=>toast('已复制机器码')).catch(manual);
  }else{manual();}
}
async function activateLic(){
  const key=document.getElementById('lic_key').value.trim();
  if(!key){toast('请输入授权码','err');return;}
  const res=await api('/api/license/activate',{key});
  if(!res.ok){toast('激活失败：'+(res.message||'').replace(/^Error: /,''),'err');return;}
  toast('授权成功：'+(res.data.licensee||'')+'，请重新登录');
  setTimeout(()=>location.reload(),900);
}
async function deactivateLic(){
  const res=await api('/api/license/deactivate',{});
  if(!res.ok){toast('操作失败','err');return;}
  toast('已取消授权，页面即将刷新');
  setTimeout(()=>location.reload(),900);
}

/* ============================ live instances ============================ */
async function renderLive(){
  let h='<h2>实例纳管</h2><div class="sub">在线实例登记与测活 —— 「在线」侧的入口：先纳管，出事时第一时间知道该连谁、止血谁</div>';
  h+='<div class="card"><h3>登记实例</h3><div class="fields">'+
     '<div class="f"><label>引擎</label><select id="li_engine"><option value="mysql">MySQL</option><option value="oracle">Oracle</option></select></div>'+
     '<div class="f"><label>名称</label><input id="li_name" placeholder="生产-订单库（可选）"></div>'+
     '<div class="f"><label>主机</label><input id="li_host" placeholder="10.0.0.11"></div>'+
     '<div class="f"><label>端口</label><input id="li_port" type="number" placeholder="3306 / 1521"></div>'+
     '<div class="f"><label>服务名 / 库名</label><input id="li_service" placeholder="ORCL / testdb（可选）"></div>'+
     '<div class="f"><label>用户</label><input id="li_user" placeholder="可选"></div>'+
     '<div class="f"><label>密码</label><input id="li_pass" type="password" placeholder="可选"></div>'+
     '<div class="f"><label>datadir / oradata（数据目录）</label><input id="li_dd" placeholder="MySQL: /data/mysql · Oracle: /u01/app/oracle/oradata/ORCL（启用在线恢复必填）"></div>'+
     '<div class="f"><label>binlog 目录（MySQL，留空用 datadir）</label><input id="li_bld" placeholder="/data/mysql"></div>'+
     '</div><div class="row"><button class="primary" id="li_add">登记</button>'+
     '<span class="hint">测活零依赖：MySQL 解析服务端握手包取版本；Oracle 探测监听端口。填 datadir 后可直接从实例发起恢复。</span></div></div>';
  h+='<div class="card"><h3>已纳管实例</h3><div id="li_list"><span class="hint">加载中…</span></div></div>';
  $('#view').innerHTML=h;
  $('#li_add').onclick=addInstance;
  await refreshInstances();
}
async function refreshInstances(){
  const res=await api('/api/instances',{});
  const box=document.getElementById('li_list');
  if(!box)return;
  if(!res.ok){box.innerHTML='<span class="err">'+esc(res.message||'')+'</span>';return;}
  const rows=res.data.instances||[];
  if(!rows.length){box.innerHTML='<span class="hint">暂无实例。填好上方表单点「登记」。</span>';return;}
  let t='<table><tr><th>名称</th><th>引擎</th><th>地址</th><th>服务/库</th><th>最近测活</th><th>操作</th></tr>';
  rows.forEach(r=>{
    const lt=r.last_test;
    const st=lt?(lt.ok?'<span class="ok">'+esc(lt.detail)+'</span> <span class="hint">'+esc(lt.ts)+'</span>'
                :'<span class="err">'+esc(lt.detail)+'</span> <span class="hint">'+esc(lt.ts)+'</span>')
              :'<span class="hint">未检测</span>';
    const wiz=r.engine==='mysql'
      ?'<button onclick="openWizard(\''+r.id+'\',\'flash\')">binlog 闪回</button> '+
       '<button onclick="openWizard(\''+r.id+'\',\'ibd\')">表空间恢复</button> '
      :'<button onclick="openWizard(\''+r.id+'\',\'orafiles\')">数据文件恢复</button> ';
    t+='<tr><td>'+esc(r.name)+'</td>'+
       '<td><span class="pill">'+(r.engine==='oracle'?'ORA':'MY')+'</span></td>'+
       '<td>'+esc(r.host+':'+r.port)+'</td><td>'+esc(r.service||'-')+'</td><td>'+st+'</td>'+
       '<td>'+wiz+'<button onclick="testInstance(\''+r.id+'\')">测活</button> '+
       '<button class="danger" onclick="delInstance(\''+r.id+'\')">删除</button></td></tr>';
  });
  t+='</table><div id="wiz_box" class="card" style="margin-top:14px;display:none"><h3>在线恢复向导</h3>'+
     '<span class="hint">点击上方实例的「binlog 闪回」或「表空间恢复」开始</span></div>';
  // show wizard container when a wizard is open
  box.innerHTML=t;
  const wb=document.getElementById('wiz_box');
  if(wb)wb.style.display=wizInst?'block':'none';
  if(wizInst)renderWizard();
}
async function addInstance(){
  const data={engine:$('#li_engine').value,name:$('#li_name').value,host:$('#li_host').value,
              port:$('#li_port').value,service:$('#li_service').value,
              user:$('#li_user').value,password:$('#li_pass').value,
              datadir:$('#li_dd').value,binlogdir:$('#li_bld').value};
  if(!data.host){toast('主机不能为空','err');return;}
  const res=await api('/api/instances/add',data);
  if(!res.ok){toast('登记失败：'+res.message,'err');return;}
  toast('已登记：'+res.data.instance.name);
  $('#li_name').value='';$('#li_host').value='';$('#li_port').value='';
  refreshInstances();
}
async function testInstance(id){
  toast('测活中…');
  const res=await api('/api/instances/test',{id});
  if(!res.ok){toast('测活失败：'+res.message,'err');return;}
  const lt=res.data.last_test;
  toast((lt.ok?'在线：':'离线：')+lt.detail,lt.ok?'':'err');
  refreshInstances();
}
async function delInstance(id){
  const res=await api('/api/instances/del',{id});
  if(!res.ok){toast('删除失败：'+res.message,'err');return;}
  toast('已删除');
  refreshInstances();
}

/* ---- online recovery wizard (per-instance expandable row) ---- */
let wizInst=null;
async function openWizard(id,scenario){
  wizInst={id,scenario};
  await renderWizard();
}
async function renderWizard(){
  if(!wizInst)return;
  const box=document.getElementById('wiz_box');
  if(!box)return;
  const s=wizInst.scenario;
  let h='<h3>'+(s==='flash'?'binlog 闪回（误删行 → 反向 SQL）':s==='ibd'?'表空间离线恢复（DROP/坏页 → 行数据）':s==='orafiles'?'Oracle 数据文件恢复（行级卸载，含误删行）':'在线恢复向导')+'</h3>';
  if(s==='flash'){
    h+='<div class="row" style="margin-top:0"><button onclick="wizListLogs()">① 列出 binlog 文件</button>'+
       '<input id="wz_log" placeholder="binlog 文件名，如 mysql-bin.000028" style="width:auto;min-width:240px">'+
       '<input id="wz_table" placeholder="表名（可选过滤）" style="width:auto;min-width:140px">'+
       '<button class="primary" onclick="wizFlash()">② 生成反向 SQL</button></div>';
  }else if(s==='ibd'){
    h+='<div class="row" style="margin-top:0"><input id="wz_db" placeholder="库名" style="width:auto;min-width:140px">'+
       '<button onclick="wizListIbds()">① 列出 .ibd</button>'+
       '<input id="wz_tbl" placeholder="表名" style="width:auto;min-width:140px">'+
       '<input id="wz_cols" placeholder="列定义（可选，留空用 SDI）" style="width:auto;min-width:200px">'+
       '<button class="primary" onclick="wizRecover()">② 离线恢复</button></div>';
  }else if(s==='orafiles'){
    h+='<div class="row" style="margin-top:0"><button onclick="wizListDbf()">① 列出数据文件</button>'+
       '<select id="wz_dbf" style="width:auto;min-width:260px"></select>'+
       '<label style="color:var(--mute)"><input type="checkbox" id="wz_ora_del" checked> 含已删行</label>'+
       '<button class="primary" onclick="wizOraUnload()">② 行级卸载</button></div>';
  }
  h+='<div id="wiz_out" style="margin-top:12px"></div>';
  box.innerHTML=h;
}
async function wizListLogs(){
  const res=await api('/api/online/mysql/logs',{id:wizInst.id});
  const box=document.getElementById('wiz_out');
  if(!res.ok){box.innerHTML='<span class="err">'+esc(res.message.replace(/^Error: /,''))+'</span>';return;}
  wizInst.binlogdir=res.data.binlogdir;
  const logs=res.data.logs||[];
  box.innerHTML='<div class="hint">binlog 目录：'+esc(res.data.binlogdir)+'，共 '+logs.length+' 个</div>'+
    '<select id="wz_log_sel" style="margin-top:6px">'+logs.map(l=>'<option>'+esc(l)+'</option>').join('')+'</select>'+
    ' <input id="wz_tbl2" placeholder="表名（可选过滤）" style="width:auto;min-width:140px">'+
    ' <button class="primary" onclick="wizFlashSel()">生成反向 SQL</button>';
  if(logs.length)document.getElementById('wz_log').value=logs[logs.length-1];
}
function wizFlashSel(){
  wizInst.log=document.getElementById('wz_log_sel').value;
  const t=document.getElementById('wz_tbl2');
  if(t&&t.value)document.getElementById('wz_table').value=t.value;
  wizFlash();
}
async function wizFlash(){
  const source=wizInst, log=document.getElementById('wz_log').value;
  if(!log){toast('请选择 binlog 文件','err');return;}
  const box=document.getElementById('wiz_out'),table=document.getElementById('wz_table').value;
  const request=source.preview={};
  box.innerHTML='<span class="hint">解析中…</span>';
  const res=await api('/api/online/mysql/flash',{id:source.id,log,table});
  if(source!==wizInst||source.preview!==request)return;
  if(!res.ok){box.textContent=res.message;return;}
  const data=res.data;
  box.innerHTML='<div class="hint">反向 SQL 共 '+data.total+' 条（预览前 50 行）→ '+esc(data.out)+'</div>'+
    '<pre style="max-height:240px">'+esc(data.sql.join('\n'))+'</pre>';
  const info=document.createElement('div');
  box.appendChild(info);
  if(!data.gtids.length){info.textContent=table?'清空表名重新预览，才能按完整事务重建。':'未找到可选 GTID。';return;}
  const list=await api('/api/instances',{});
  if(source!==wizInst||source.preview!==request)return;
  const targets=list.ok?list.data.instances.filter(r=>r.engine==='mysql'&&r.id!==source.id&&r.service):[];
  if(!targets.length){info.textContent='请先登记带默认库的 MySQL 隔离副本。';return;}
  info.innerHTML='<p>仅使用所选事务刚提交后的静态副本。临时表撤销后导出涉及的整表，不写回原表。需要 PyMySQL。</p>'+
    '<div class="row">GTID<select></select>隔离副本<select></select><button class="primary">重建并导出</button></div><pre></pre>';
  const [txn,target]=info.querySelectorAll('select'), button=info.querySelector('button');
  txn.add(new Option('选择事务',''));
  target.add(new Option('选择副本',''));
  for(const id of data.gtids)txn.add(new Option(id,id));
  for(const t of targets)target.add(new Option(t.name+' '+t.host+':'+t.port+'/'+t.service,t.id));
  button.onclick=()=>{
    const gtid=txn.value,target_id=target.value;
    if(!gtid||!target_id){toast('请选择事务和隔离副本','err');return;}
    confirmBox('确认隔离重建',log+' / '+gtid+' → '+target.selectedOptions[0].text,'导出整表',async()=>{
      if(source!==wizInst||source.preview!==request||button.disabled)return;
      button.disabled=true;
      try{
        const r=await api('/api/online/mysql/apply',{id:source.id,log,gtid,target_id,binlog_sha256:data.binlog_sha256});
        info.querySelector('pre').textContent=r.ok?gtid+' 已导出 '+Object.keys(r.data.tables).length+' 张表，共 '+r.data.rows+' 行 → '+r.data.out:r.message;
      }finally{button.disabled=false;}
    });
  };
}
async function wizListIbds(){
  const db=document.getElementById('wz_db').value;
  const res=await api('/api/online/mysql/ibds',{id:wizInst.id,db});
  const box=document.getElementById('wiz_out');
  if(!res.ok){box.innerHTML='<span class="err">'+esc(res.message.replace(/^Error: /,''))+'</span>';return;}
  const ibds=res.data.ibds||[];
  box.innerHTML='<div class="hint">目录：'+esc(res.data.dbdir)+'，共 '+ibds.length+' 个 .ibd</div>'+
    '<select id="wz_ibd_sel" style="margin-top:6px">'+ibds.map(l=>'<option>'+esc(l)+'</option>').join('')+'</select>'+
    ' <input id="wz_cols2" placeholder="列定义（可选，8.0 自动用 SDI）" style="width:auto;min-width:220px">'+
    ' <button class="primary" onclick="wizRecoverSel()">离线恢复</button>';
}
function wizRecoverSel(){
  wizInst.db=document.getElementById('wz_db').value;
  document.getElementById('wz_tbl').value=document.getElementById('wz_ibd_sel').value;
  const c=document.getElementById('wz_cols2');
  if(c&&c.value)document.getElementById('wz_cols').value=c.value;
  wizRecover();
}
async function wizRecover(){
  const db=document.getElementById('wz_db').value;
  const tbl=document.getElementById('wz_tbl').value;
  if(!db||!tbl){toast('请填写库名和表名','err');return;}
  const box=document.getElementById('wiz_out');
  box.innerHTML='<span class="hint">离线恢复中…</span>';
  const res=await api('/api/online/mysql/recover',{id:wizInst.id,db,table:tbl,
    cols:document.getElementById('wz_cols').value});
  if(!res.ok){box.innerHTML='<span class="err">'+esc(res.message.replace(/^Error: /,''))+'</span>';return;}
  const d=res.data;
  let h='<div class="hint">恢复完成：共 '+d.rows+' 行（活 '+(d.rows-(d.deleted||0))+' / 已删 '+(d.deleted||0)+'）→ '+esc(d.out||'')+'</div>';
  h+='<pre style="margin-top:8px;max-height:240px">'+esc((d.preview||[]).join('\n'))+'</pre>';
  box.innerHTML=h;
}

/* ---- Oracle wizard ---- */
async function wizListDbf(){
  const box=document.getElementById('wiz_out');
  box.innerHTML='<span class="hint">扫描数据文件中…</span>';
  const res=await api('/api/online/oracle/files',{id:wizInst.id});
  if(!res.ok){box.innerHTML='<span class="err">'+esc(res.message.replace(/^Error: /,''))+'</span>';return;}
  const files=res.data.files||[];
  if(!files.length){box.innerHTML='<span class="err">oradata 下未找到 .dbf 文件</span>';return;}
  wizInst.oradata=res.data.oradata;
  const sel=document.getElementById('wz_dbf');
  sel.innerHTML=files.map(f=>'<option value="'+esc(f.path)+'">'+esc(f.rel)+'（'+Math.round(f.size/1048576*10)/10+' MB）</option>').join('');
  box.innerHTML='<div class="hint">oradata：'+esc(res.data.oradata)+'，共 '+files.length+' 个数据文件。选择文件后点「行级卸载」。</div>';
  toast('找到 '+files.length+' 个数据文件');
}
async function wizOraUnload(){
  const f=document.getElementById('wz_dbf').value;
  if(!f){toast('请先列出并选择数据文件','err');return;}
  const box=document.getElementById('wiz_out');
  box.innerHTML='<span class="hint">行级卸载中…（大文件可能耗时，请稍候）</span>';
  const res=await api('/api/online/oracle/unload',{id:wizInst.id,file:f,
    deleted:document.getElementById('wz_ora_del').checked?'1':'',
    format:'csv'});
  if(!res.ok){box.innerHTML='<span class="err">'+esc(res.message.replace(/^Error: /,''))+'</span>';return;}
  const d=res.data;
  let h='<div class="hint">卸载完成：'+esc(JSON.stringify(Object.fromEntries(Object.entries(d).filter(([k,v])=>['rows','live','deleted','output','blocks'].includes(k)))))+'</div>';
  h+='<pre style="margin-top:8px;max-height:240px">'+esc((d.preview||[]).join('\n'))+'</pre>';
  box.innerHTML=h;
  toast('Oracle 数据文件卸载完成');
}

/* ============================ jobs ============================ */
function renderJobs(){
  let h='<h2>任务中心</h2><div class="sub">长任务（扫描/雕刻/镜像）在后台执行，可在此查看进度与日志</div>';
  h+='<div class="card"><div id="jlist"><span class="hint">加载中…</span></div></div>';
  $('#view').innerHTML=h;
  pollJobs();
}

async function diskCancelJob(id){
  try{const r=await api('/api/job/cancel',{id});toast(r.ok?'已请求取消，等待当前读取结束':r.message,r.ok?'':'err');}
  catch(e){toast('取消请求失败：'+e,'err');}
}
async function diskJobDetails(id){
  try{
    const r=await api('/api/job/status',{id});
    if(!r.ok){toast(r.message,'err');return;}
    const j=r.data;
    let h='<h3>任务 '+esc(j.id)+' · '+esc(j.status)+'</h3>';
    if(j.error)h+='<pre>'+esc(j.error)+'</pre>';
    h+=j.result?renderData(j.name,j.result):'<div class="hint">尚无结果</div>';
    if(j.log)h+='<pre>'+esc(j.log.join('\n'))+'</pre>';
    h+='<button onclick="closeMask()">关闭</button>';
    $('#modal').innerHTML=h;$('#mask').classList.add('on');
  }catch(e){toast('任务详情失败：'+e,'err');}
}
async function pollJobs(once){
  let res;
  try{ res=await api('/api/job/list',{limit:'30'}); }catch(e){ if(!once)setTimeout(pollJobs,3000); return; }
  const box=document.getElementById('jlist');
  if(!box)return;
  if(!res.ok||!res.data||!res.data.jobs.length){
    box.innerHTML='<span class="hint">暂无任务。到各面板执行长任务（如磁盘扫描、文件雕刻）会显示在这里。</span>';
  }else{
    box.innerHTML=res.data.jobs.map(j=>{
      const cls=j.status==='done'?'ok':(j.status==='error'?'err':(j.status==='cancelled'?'warn':''));
      const indet=j.progress<0;
      return '<div class="job">'+
        '<div class="t"><span><b>'+esc(j.name)+'</b> <span class="pill '+cls+'">'+esc(j.status)+'</span>'+
        ' <span class="hint">'+esc(j.message||'')+'</span></span>'+
        '<span class="hint">'+esc(j.elapsed)+'s · '+esc(j.id)+'</span></div>'+
        '<div class="bar '+(indet?'indet':'')+'"><i style="width:'+
          (indet?'0':Math.round((j.progress||0)*100))+'%"></i></div>'+
        '<div class="row"><button onclick="diskJobDetails(\''+esc(j.id)+'\')">结果与报告</button>'+
        ((j.status==='running'||j.status==='queued')?'<button onclick="diskCancelJob(\''+esc(j.id)+'\')">取消任务</button>':'')+'</div>'+
        (j.error?'<div class="err" style="margin-top:6px">'+esc(j.error)+'</div>':'')+
        (j.log&&j.log.length?'<div class="log">'+esc(j.log.slice(-12).join('\n'))+'</div>':'')+
        '</div>';
    }).join('');
  }
  const any=res.data&&res.data.jobs.some(j=>j.status==='running'||j.status==='queued');
  if(!once&&any) setTimeout(pollJobs,1500);
  else if(!once) setTimeout(pollJobs,5000);
  if(document.getElementById('jlist')) return;
}

/* ============================ file browser ============================ */
let bpath='/';
function browse(){
  bpath='/';
  openBrowse();
}
async function openBrowse(){
  const res=await api('/api/listdir',{path:bpath});
  let h='<h3>选择文件</h3><div class="hint">当前：'+esc(bpath)+'</div>';
  if(!res.ok){ h+='<div class="err">'+esc(res.message)+'</div>'; }
  else{
    h+='<div style="max-height:46vh;overflow:auto;border:1px solid var(--line);border-radius:8px;margin:10px 0">';
    h+='<table>';
    if(bpath!=='/'){
      const up=bpath.replace(/\/+$/,'').split('/').slice(0,-1).join('/')||'/';
      h+='<tr><td><a href="#" onclick="bgo(\''+esc(up)+'\')">↑ 上级目录</a></td></tr>';
    }
    res.data.entries.forEach(e=>{
      if(e.endsWith('/')){
        const np=(bpath==='/'?'':bpath)+e;
        h+='<tr><td><a href="#" onclick="bgo(\''+esc(np)+'\')">📁 '+esc(e)+'</a></td></tr>';
      }else{
        h+='<tr><td><a href="#" onclick="bpick(\''+esc((bpath==='/'?'':bpath)+e)+'\')">📄 '+esc(e)+'</a></td></tr>';
      }
    });
    h+='</table></div>';
  }
  h+='<div class="row"><button onclick="closeMask()">关闭</button></div>';
  $('#modal').innerHTML=h;
  $('#mask').classList.add('on');
}
function bgo(p){ bpath=p; openBrowse(); }
function bpick(p){ $('#gfile').value=p; state.file=p; closeMask(); toast('已选择：'+p); }

async function doUpload(inp){
  const f=inp.files&&inp.files[0];
  if(!f)return;
  if(f.size>3.5*1024*1024*1024){toast('文件超过 4GB 上限，请用 scp 传到服务器后直接填路径','err');inp.value='';return;}
  toast('上传中：'+f.name+'（'+Math.round(f.size/1048576*10)/10+' MB）…');
  const fd=new FormData();fd.append('file',f);
  const r=await fetch('/api/upload',{method:'POST',body:fd});
  if(r.status===401){showLogin();inp.value='';return;}
  const res=await r.json();
  inp.value='';
  if(!res.ok){toast('上传失败：'+(res.message||'').replace(/^Error: /,''),'err');return;}
  $('#gfile').value=res.data.path;state.file=res.data.path;
  toast('已上传：'+res.data.path+'（'+Math.round(res.data.size/1048576*10)/10+' MB），可直接载入信息');
}
async function loadInfo(){
  if(!gfile()){ toast('请先填写或浏览选择文件','err'); return; }
  go('info');
  setTimeout(()=>{document.getElementById('f_block').value='1';$('#run').click();},50);
}

/* ============================ boot ============================ */
$('#theme').onclick=()=>{
  const cur=document.documentElement.getAttribute('data-theme');
  const nxt=cur==='dark'?'light':'dark';
  document.documentElement.setAttribute('data-theme',nxt);
  localStorage.setItem('obf_theme',nxt);
};
(function(){
  const t=localStorage.getItem('obf_theme');
  if(t)document.documentElement.setAttribute('data-theme',t);
})();

/* ============================ auth ============================ */
function showLogin(){
  $('#login').style.display='flex';
  $('#who').style.display='none';$('#logout').style.display='none';
  setTimeout(()=>{const u=$('#lg_user');if(u)u.focus();},60);
}
function showApp(user){
  $('#login').style.display='none';
  $('#who').style.display='';$('#who').textContent='● '+user;
  $('#logout').style.display='';
}
async function doLogin(){
  $('#lg_msg').textContent='';
  const res=await api('/api/login',{user:$('#lg_user').value,password:$('#lg_pass').value}).catch(()=>null);
  if(!res||!res.ok){$('#lg_msg').textContent=(res&&res.message)||'登录失败';return;}
  $('#lg_pass').value='';
  showApp(res.data.user);
  initApp();
}
$('#lg_go').onclick=doLogin;
$('#lg_user').addEventListener('keydown',e=>{if(e.key==='Enter')$('#lg_pass').focus();});
$('#lg_pass').addEventListener('keydown',e=>{if(e.key==='Enter')doLogin();});
$('#logout').onclick=async()=>{ await api('/api/logout',{}).catch(()=>null); showLogin(); };

let appInited=false;
async function initApp(){
  if(appInited){go(state.panel||'home');return;}
  appInited=true;
  try{
    const v=await apiGet('/api/version');
    // "oracle_block_fix v1.9.0" -> "v1.9.0" (internal tool name stays in CLI)
    if(v.ok)$('#ver').textContent=(v.data.version||'').split(' ').pop();
  }catch(e){}
  try{
    const t=await api('/api/linux/types',{});
    $('#env').textContent=t.ok?('雕刻类型 '+t.data.types.length+' 种'):'环境就绪';
  }catch(e){ $('#env').textContent='环境就绪'; }
  renderNav();
  let lic=null;
  try{ lic=await apiGet('/api/license'); }catch(e){}
  const d=(lic&&lic.ok&&lic.data)||null;
  if(d&&d.licensed){
    $('#lic').style.display='';
    $('#lic').textContent='◆ '+(d.licensee||'已授权')+(d.expiry?' · '+d.expiry:' · 永久');
    go('home');
  }else{
    go('activate');
  }
}
(async function boot(){
  const s=await apiGet('/api/session').catch(()=>null);
  if(s&&s.ok&&s.data&&s.data.authed){ showApp(s.data.user); initApp(); }
  else showLogin();
})();
</script>
</body>
</html>
"""
