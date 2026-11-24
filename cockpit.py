# File: cockpit.py
# Directory: specflow-reference/
"""The founder's cockpit: one page for the three workflows, the live board, inbox, storage and versions.

Every AI step works two ways: automatic (provider configured + consent ticked) or copy/paste
(the cockpit gives you the prompt; you paste the AI's answer back)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading

import adopt
import architecture as archlib
import fleet as fleetlib
import json as _json  # noqa: F401
import plan as planlib
import protocol
import risk
import routing

_lock = threading.Lock()


def _f(name, default=None):
    v = os.environ.get(name)
    try:
        return float(v) if v else default
    except ValueError:
        return default


class Cockpit:
    def __init__(self, desk):
        self.desk = desk
        workers = int(_f("SPECFLOW_AGENTS", 8))
        self.fleet = fleetlib.Fleet(desk.root, provider=desk.provider, llm_workers=workers, desk=desk)
        self.w1_path = desk.state / "workflow1.json"

    # ---------- Workflow 1 ----------
    def w1(self):
        try:
            return json.loads(self.w1_path.read_text())
        except (OSError, ValueError):
            return {"stage": "idea"}

    def _save(self, st):
        tmp = self.w1_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1))
        os.replace(tmp, self.w1_path)
        return st

    def _ai(self, prompt):
        """Returns the reply text, or None when the founder must copy/paste."""
        if not (self.desk.provider and self.desk.provider_consent()):
            return None
        leaks = risk.scan_secrets(prompt)
        if leaks:
            raise ValueError("Possible secrets in what would be sent (" + ", ".join(leaks) + "). Nothing was sent")
        return self.desk.provider.complete("You are a precise senior software architect.", prompt, max_tokens=16000,
                                           role="plan")["text"]

    def _context(self):
        st = (self.fleet.integ / "STATE.md")
        return st.read_text()[:6000] if st.exists() else ""

    def w1_idea(self, idea):
        if not isinstance(idea, str) or len(idea.strip()) < 10:
            raise ValueError("Describe the idea in at least a sentence")
        st = {"stage": "brief", "idea": idea, "prompt": planlib.brief_prompt(idea, self._context())}
        reply = self._ai(st["prompt"])
        if reply is not None:
            return self.w1_reply(reply, st)
        return self._save(st)

    def w1_reply(self, text, st=None):
        st = st or self.w1()
        if st.get("stage") == "brief":
            brief = planlib.parse_json_reply(text)
            if not isinstance(brief.get("questions"), list):
                raise ValueError("The brief has no questions list; ask the AI to follow the format")
            st.update(stage="decide", brief=brief, prompt="")
        elif st.get("stage") == "plan":
            draft = planlib.parse_json_reply(text)
            try:
                planlib.validate(draft, self.fleet.integ)
                st.update(stage="review", draft=draft, errors="", prompt="")
            except ValueError as e:
                st.update(draft=draft, errors=str(e), repairs=st.get("repairs", 0) + 1,
                          prompt=st["base_prompt"] + "\n\nYour previous plan was rejected:\n" + str(e) +
                          "\nReturn the full corrected plan JSON.")
                if self.desk.provider and self.desk.provider_consent() and st["repairs"] <= 2:
                    self._save(st)
                    return self.w1_reply(self._ai(st["prompt"]), st)
        else:
            raise ValueError("Nothing is waiting for an AI reply right now")
        return self._save(st)

    def w1_answers(self, answers, frontend="htmx+js"):
        st = self.w1()
        if st.get("stage") != "decide":
            raise ValueError("Generate the brief first")
        arch = st.get("architecture") or {"template": archlib.DEFAULT}
        tpl = archlib.resolve(arch)
        if tpl["frontend_choices"] and frontend not in tpl["frontend_choices"]:
            raise ValueError("Frontend must be one of " + ", ".join(tpl["frontend_choices"]))
        existing = planlib.load(self.fleet.integ)
        base = planlib.blueprint_prompt(st["brief"], answers or {}, arch, frontend, existing, root=self.fleet.integ)
        st.update(stage="plan", answers=answers, base_prompt=base, prompt=base, repairs=0)
        reply = self._ai(base)
        if reply is not None:
            return self.w1_reply(reply, st)
        return self._save(st)

    # ---------- architecture ----------
    def arch_templates(self):
        return [{"id": k, "title": v["title"]} for k, v in archlib.TEMPLATES.items()]

    def arch_prompt(self):
        st = self.w1()
        ctx = st.get("idea", "")
        if st.get("brief"):
            ctx += "\nBrief: " + json.dumps({k: st["brief"].get(k) for k in ("title", "problem", "outcome")})
        return {"prompt": archlib.export_prompt(ctx)}

    def arch_set(self, template=None, pasted=None):
        st = self.w1()
        if pasted:
            brief = archlib.validate_brief(planlib.parse_json_reply(pasted))
            arch = {"template": "custom", "brief": brief}
        elif template in archlib.TEMPLATES:
            arch = {"template": template}
        else:
            raise ValueError("Choose a template or paste an architecture")
        tpl = archlib.resolve(arch)
        st["architecture"] = arch
        self._save(st)
        known = archlib.load_checks(self.fleet.integ)
        proposed = [c for c in (arch.get("brief") or {}).get("proposed_checks", []) if c["name"] not in known]
        return {"title": tpl["title"], "rules": tpl["rules"], "stack": tpl["stack"], "proposed_checks": proposed}

    def approve_checks(self, names):
        st = self.w1()
        proposed = {c["name"]: c for c in ((st.get("architecture") or {}).get("brief") or {}).get("proposed_checks", [])}
        chosen = [proposed[n] for n in names if n in proposed]
        if not chosen:
            raise ValueError("No proposed checks selected")
        with self.fleet.integrate_lock:
            out = archlib.approve_checks(self.fleet.integ, chosen)
            self.fleet._commit("Approve custom checks: " + ", ".join(out["approved"]), [archlib.CHECKS_FILE])
        return out

    def w1_materialize(self):
        st = self.w1()
        if st.get("stage") != "review":
            raise ValueError("No validated plan to write yet")
        draft = st["draft"]
        existing = planlib.load(self.fleet.integ)
        if existing:  # extension: keep existing entries exactly, add new ones
            have = {f["path"] for f in existing["files"]}
            draft["files"] = existing["files"] + [f for f in draft["files"] if f["path"] not in have]
            mids = {m["id"] for m in existing["modules"]}
            draft["modules"] = existing["modules"] + [m for m in draft["modules"] if m["id"] not in mids]
            pids = {p["id"] for p in existing.get("products", [])}
            draft["products"] = existing.get("products", []) + [p for p in draft.get("products", []) if p["id"] not in pids]
            draft["adrs"] = existing.get("adrs", []) + draft.get("adrs", [])
        with self.fleet.integrate_lock:
            written = planlib.materialize(self.fleet.integ, draft, st.get("brief"))   # staged exactly (F-11)
            self.fleet._commit("SpecFlow plan: " + st["brief"].get("title", "project"), written)
        self._save({"stage": "idea", "last": st["brief"].get("title", "")})
        return {"written": len(written), "files": len(draft["files"])}

    def w1_reset(self):
        return self._save({"stage": "idea"})

    # ---------- Workflow 3 ----------
    def adopt_scan(self):
        return adopt.scan(self.desk.root, _f("SPECFLOW_PRICE_IN_PER_MTOK"), _f("SPECFLOW_PRICE_OUT_PER_MTOK"))

    def adopt_apply(self):
        proposed, notes = adopt.propose(self.desk.root)
        existing = planlib.load(self.fleet.integ)
        if existing:
            raise ValueError("This project already has a SpecFlow plan; use Workflow 1 to extend it")
        with self.fleet.integrate_lock:
            written = planlib.materialize(self.fleet.integ, proposed)
            # Stage exactly what SpecFlow wrote, never `add -A` (F-11). Header jobs wait for an explicit click.
            self.fleet._commit("SpecFlow: adopt existing project", written)
        q = self.fleet.enqueue("adopt")
        return {"files": len(proposed["files"]), "modules": len(proposed["modules"]), "notes": notes, **q}

    # ---------- board ----------
    def board(self):
        p = planlib.load(self.fleet.integ)
        snap = self.fleet.snapshot()
        snap.update(workflow1={k: v for k, v in self.w1().items() if k not in ("base_prompt",)},
                    plan={"modules": p["modules"], "products": p.get("products", []), "files": len(p["files"]),
                          "stack": p["project"].get("stack")} if p else None,
                    automatic=bool(self.desk.provider and self.desk.provider_consent()),
                    inbox=self.desk.snapshot()["inbox"][:30], consent=self.desk.provider_consent(),
                    architecture=archlib.resolve((p or {}).get("project", {}).get("architecture")
                                                 or self.w1().get("architecture"))["title"],
                    arch_templates=self.arch_templates(),
                    custom_checks=sorted(archlib.load_checks(self.fleet.integ)),
                    models=(self.desk.provider.describe() if hasattr(self.desk.provider, "describe") else None),
                    provider_problems=self.desk.provider_missing)
        return snap


def get(desk) -> Cockpit:
    with _lock:
        if getattr(desk, "cockpit", None) is None:
            desk.cockpit = Cockpit(desk)
        return desk.cockpit


def _clean(desk, f, body):
    if f.inflight or (f.thread is not None and f.thread.is_alive()) or desk.busy:
        raise ValueError("Agents or checks are running; pause them before cleaning")
    with f.integrate_lock:
        return adopt.clean(desk.root, body["token"], body.get("groups", []))


def route(desk, path: str, body: dict):
    c = get(desk)
    f = c.fleet
    table = {
        "/api/w1/idea": lambda: c.w1_idea(body["idea"]),
        "/api/w1/reply": lambda: c.w1_reply(body["text"]),
        "/api/w1/answers": lambda: c.w1_answers(body.get("answers", {}), body.get("frontend", "htmx+js")),
        "/api/w1/materialize": c.w1_materialize,
        "/api/w1/reset": c.w1_reset,
        "/api/fleet/enqueue": lambda: f.enqueue(body["phase"]),
        "/api/fleet/start": lambda: (f.start(), {"started": True})[1],
        "/api/fleet/pause": lambda: (f.pause(), {"paused": True})[1],
        "/api/fleet/approve": lambda: (f.approve(body.get("value", True) is True), {"approved": body.get("value", True)})[1],
        "/api/fleet/prompt": lambda: {"prompt": f.manual_prompt(body["id"])},
        "/api/fleet/reply": lambda: f.manual_reply(body["id"], body["text"]),
        "/api/fleet/retry": lambda: (f.retry(body["id"]), {"queued": True})[1],
        "/api/fleet/set-status": lambda: (f.set_status(body["id"], body["status"]), {"saved": True})[1],
        "/api/fleet/checkpoint": f.run_checkpoint,
        "/api/fleet/revert": f.revert_to_last_good,
        "/api/fleet/continue": lambda: (f.continue_anyway(), {"ok": True})[1],
        "/api/fleet/accept": lambda: f.accept_batch(waive=body.get("waive") is True, reason=str(body.get("reason") or "")),
        "/api/fleet/low-memory": lambda: (f.allow_low_memory(body.get("on") is True), {"override": body.get("on") is True})[1],
        "/api/w1/arch-prompt": c.arch_prompt,
        "/api/w1/arch": lambda: c.arch_set(body.get("template"), body.get("pasted")),
        "/api/checks/approve": lambda: c.approve_checks(body.get("names", [])),
        "/api/fleet/sync": f.sync,
        "/api/fleet/restore": lambda: f.restore_module(body["module"], body["version"]),
        "/api/fleet/package": lambda: planlib.package(f.integ, body["product"], desk.state / "exports"),
        "/api/models/template": lambda: {"path": routing.write_template(desk.root)},
        "/api/adopt/scan": c.adopt_scan,
        "/api/adopt/apply": c.adopt_apply,
        "/api/adopt/clean": lambda: _clean(desk, f, body),
    }
    if path not in table:
        raise KeyError(path)
    return table[path]()


HTML = r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SpecFlow Cockpit</title><style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#17202b;--mute:#5d6b7a;--line:#dde3ea;--acc:#2f6fdd;--ok:#1f8a4c;--warn:#b7791f;--bad:#c53030;--run:#6b46c1}
@media (prefers-color-scheme:dark){:root{--bg:#0f141b;--card:#171e27;--ink:#e6edf5;--mute:#93a3b5;--line:#2a3542;--acc:#6aa0ff;--ok:#48bb78;--warn:#ecc94b;--bad:#fc8181;--run:#b794f4}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
header{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:14px 16px;border-bottom:1px solid var(--line);background:var(--card);position:sticky;top:0;z-index:2}
header h1{font-size:18px;margin:0}nav{display:flex;gap:6px;flex-wrap:wrap}nav button{background:none;color:var(--ink);border:1px solid var(--line)}nav button.on{background:var(--acc);color:#fff;border-color:var(--acc)}
main{max-width:1200px;margin:auto;padding:16px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:14px}
h2{font-size:16px;margin:0 0 10px}p{margin:6px 0;color:var(--mute)}button{font:inherit;padding:7px 12px;border-radius:8px;border:1px solid var(--acc);background:var(--acc);color:#fff;cursor:pointer;margin:3px 4px 3px 0}
button.sec{background:none;color:var(--acc)}button:disabled{opacity:.45;cursor:default}textarea,input,select{width:100%;font:inherit;padding:8px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}textarea{min-height:110px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}.mod{border:1px solid var(--line);border-radius:10px;padding:10px}
.bar{height:8px;border-radius:4px;background:var(--line);overflow:hidden;margin:4px 0 8px}.bar i{display:block;height:100%;background:var(--ok)}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{text-align:left;padding:6px;border-bottom:1px solid var(--line);vertical-align:top}
.st{font-weight:600;font-size:12px;padding:2px 7px;border-radius:10px;border:1px solid currentColor;white-space:nowrap}
.INTEGRATED{color:var(--ok)}.RUNNING,.CHECKING,.INTEGRATING{color:var(--run)}.NEEDS_HUMAN{color:var(--bad)}.QUEUED{color:var(--mute)}.WAITING_MANUAL{color:var(--warn)}
#msg{padding:8px 12px;border-radius:8px;background:var(--card);border:1px solid var(--line);flex:1;min-width:200px}
.q{border-left:3px solid var(--acc);padding-left:10px;margin:12px 0}.tab{display:none}.tab.on{display:block}pre{white-space:pre-wrap;max-height:300px;overflow:auto;background:var(--bg);padding:8px;border-radius:8px;font-size:12px}
.wrap{overflow-x:auto}label{display:block;margin:6px 0}
</style>
<header><h1>SpecFlow Cockpit</h1><nav><button data-t="board" class="on">Board</button><button data-t="w1">1 · Idea → Plan</button><button data-t="w2">2 · Build</button><button data-t="w3">3 · Import project</button><button data-t="inbox">Inbox</button><button data-t="store">Versions & Storage</button></nav><div id="msg" role="status">Loading…</div><a href="/" style="color:var(--acc)">Single-task desk</a></header>
<main>
<section class="tab on" id="t-board"><div class="card"><h2>Project at a glance</h2><p id="headline"></p><div class="grid" id="mods"></div></div>
<div class="card"><h2>Agents working now</h2><div id="agents"><p>No agents running.</p></div></div>
<div class="card"><h2>Recent activity</h2><div class="wrap"><table id="events"></table></div></div></section>

<section class="tab" id="t-w1"><div class="card"><h2>Workflow 1 · From an idea to a planned project</h2>
<p>Dictate or paste the idea in your own words. Rough is fine. Nothing here touches running work.</p><div id="w1"></div></div></section>

<section class="tab" id="t-w2"><div class="card"><h2>Workflow 2 · Build with parallel agents</h2>
<p>Order: specs → tests → you approve → code. Each agent sees only one file's spec, its test and upstream contracts. Results land on a separate batch branch; your main project changes only when you accept the batch.</p>
<div><button data-phase="specs">Queue specs</button><button data-phase="tests">Queue tests</button><button id="approve" class="sec">Approve specs & tests</button><button data-phase="code">Queue code</button></div>
<div><button id="start">Run agents</button><button id="pause" class="sec">Pause</button><button id="checkpoint" class="sec">Check whole project</button><button id="accept">Accept batch into my project</button><button id="sync" class="sec">Sync</button></div>
<p id="evid"></p><div id="lowmem" style="display:none"><p style="color:var(--warn)">Checks are waiting: not enough free memory for even one check right now. Close other apps, or run anyway (may slow your computer).</p><button id="lowmem-go" class="sec">Run checks anyway</button></div>
<div id="cpfail" style="display:none"><p style="color:var(--bad)">The whole-project check failed after the last batch.</p><button id="revert">Undo batch to last good</button><button id="cont" class="sec">Let agents continue</button><button id="waive" class="sec">Accept anyway (records a risk waiver)</button><pre id="cplog"></pre></div>
<p id="w2stat"></p></div>
<div class="card"><h2>Models</h2><div id="models"></div>
<label><input id="consent" type="checkbox" style="width:auto"> I allow SpecFlow to send each job's small context (one file's spec, test and contracts) to the configured AI model(s)</label>
<button id="mkcfg" class="sec">Create model settings file</button></div>
<div class="card"><h2>Machine & efficiency</h2><p id="res"></p><div id="eff"></div></div>
<div class="card"><h2>Jobs</h2><p>Copy/paste mode: “Copy prompt”, paste it into any AI chat, then paste the answer here.</p>
<label>Answer for selected job<textarea id="jobreply" placeholder="Paste the AI's answer for the job you copied"></textarea></label><p id="jobsel">No job selected.</p><button id="jobsend">Verify & integrate</button>
<div class="wrap"><table id="jobs"></table></div></div></section>

<section class="tab" id="t-w3"><div class="card"><h2>Workflow 3 · Import an existing project</h2>
<p>Scans what already follows the practices, estimates the cost of the rest, and lists rebuildable junk. Nothing is changed until you press a button below.</p>
<button id="scan">Scan this project</button><div id="scanout"></div></div></section>

<section class="tab" id="t-inbox"><div class="card"><h2>Idea & feedback inbox</h2><p>Park customer feedback, UI tweaks and rough ideas here. They never enter a running agent. Send one to Workflow 1 when you are ready.</p>
<textarea id="note" placeholder="Speak or type freely"></textarea><button id="savenote">Save to inbox</button><div id="notes"></div></div></section>

<section class="tab" id="t-store"><div class="card"><h2>Feature versions</h2><p>Each module has its own version number. Restoring one module leaves every other module as it is; the restore lands in the batch for you to accept.</p><div class="wrap"><table id="vers"></table></div></div>
<div class="card"><h2>Sister products</h2><div id="prods"><p>No plan yet.</p></div></div>
<div class="card"><h2>Disk usage</h2><button id="junk" class="sec">Find rebuildable junk</button><div id="junkout"></div></div></section>
</main>
<script nonce="__TOKEN__">
const token='__TOKEN__';let B={},sel=null,lastScan=null;const $=id=>document.getElementById(id);
const say=t=>$('msg').textContent=t;
async function api(p,b){const r=await fetch('/api/'+p,{method:b?'POST':'GET',headers:{'Content-Type':'application/json','X-Studio-Token':token},...(b?{body:JSON.stringify(b)}:{})});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
function el(t,txt,cls){const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e;}
function btn(t,fn,cls){const b=el('button',t,cls);b.onclick=()=>fn().then(refresh).catch(e=>say(e.message));return b;}
function gb(n){return n>1e9?(n/1e9).toFixed(1)+' GB':n>1e6?(n/1e6).toFixed(1)+' MB':Math.round(n/1e3)+' KB';}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{document.querySelectorAll('nav button').forEach(x=>x.classList.toggle('on',x===b));document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x.id==='t-'+b.dataset.t));});
function row(cells){const tr=el('tr');cells.forEach(c=>{const td=el('td');if(c instanceof Node)td.append(c);else td.textContent=c;tr.append(td);});return tr;}
function board(){const s=B.summary||{},mods=$('mods');mods.replaceChildren();
 const all=B.jobs||[],done=all.filter(j=>j.status==='INTEGRATED').length;
 $('headline').textContent=(B.plan?B.plan.files+' files in '+B.plan.modules.length+' modules · ':'No plan yet · ')+done+'/'+all.length+' jobs done · state: '+B.state+' · '+(B.automatic?'automatic ('+B.provider+')':'copy/paste mode')+(B.usage?' · spent $'+B.usage.spent_usd.toFixed(2)+' of $'+B.usage.limit_usd.toFixed(2):'')+(B.batch_commits?' · '+B.batch_commits+' changes waiting for your acceptance':'');
 for(const m of Object.keys(s)){const box=el('div',null,'mod');box.append(el('strong',m));for(const k of Object.keys(s[m])){const c=s[m][k],tot=Object.values(c).reduce((a,b)=>a+b,0),ok=c.INTEGRATED||0;box.append(el('div',k+': '+ok+'/'+tot+(c.NEEDS_HUMAN?' · '+c.NEEDS_HUMAN+' need you':'')+(c.RUNNING||c.CHECKING?' · working':'')));const bar=el('div',null,'bar'),i=el('i');i.style.width=(tot?100*ok/tot:0)+'%';bar.append(i);box.append(bar);}mods.append(box);}
 if(!Object.keys(s).length)mods.append(el('p','Nothing queued yet. Start with Workflow 1 or 3.'));
 const ag=$('agents');ag.replaceChildren();const inf=Object.entries(B.inflight||{});if(!inf.length)ag.append(el('p','No agents running.'));for(const [j,a] of inf)ag.append(el('div',a+' → '+j));
 const ev=$('events');ev.replaceChildren();for(const e of (B.events||[]).slice(0,25))ev.append(row([new Date(e.created*1000).toLocaleTimeString(),e.job,el('span',e.action,'st '+e.action)]));}
function models(){const m=$('models');m.replaceChildren();$('consent').checked=!!B.consent;
 if(B.models){const t=el('table');t.append(row(['Role','Model','Type','Spent so far']));const u=B.models.usage_by_profile||{};
  for(const [r,v] of Object.entries(B.models.roles)){const x=u[v.profile];t.append(row([r+(r==='code'?' (escalates to debug after '+B.models.escalate_after+' failed tries)':''),v.profile+' · '+v.model,v.type,x?x.calls+' calls · $'+x.spent_usd.toFixed(3):'—']));}m.append(t);}
 else m.append(el('p',B.provider?'One model for every role: '+B.provider:'No models set up: every step uses copy/paste. Press the button below to create specflow.models.json, fill in your model names, prices and key variable names, then restart.'));
 for(const p of B.provider_problems||[])m.append(el('p','• '+p));}
function eff(){const r=B.resources||{};$('res').textContent=r.cores?'Checks run '+r.allowed_now+' at a time now (limit '+r.max+', '+r.cores+' cores, '+(r.ram_free_mb!=null?Math.round(r.ram_free_mb/102.4)/10+' GB free of '+Math.round(r.ram_total_mb/102.4)/10+' GB':'memory unknown')+'). The limit rises and falls with free memory.':'';
 const e=$('eff');e.replaceChildren();const ent=Object.entries(B.efficiency||{});if(!ent.length){e.append(el('p','No efficiency warnings on integrated code.'));}
 for(const [j,fl] of ent){const d=el('div',null,'q');d.append(el('strong',j));for(const x of fl)d.append(el('div',x));e.append(d);}}
function w2(){models();eff();const e=B.batch_evidence;$('evid').textContent=!B.batch_commits?'No batch waiting.':(e&&e.checked?(e.ok?'This batch passed its whole-project check ('+e.kind+').':'This batch FAILED its whole-project check.'):'This batch has not been checked yet; Accept will check it first.')+(B.preserved_worktrees&&B.preserved_worktrees.length?' · '+B.preserved_worktrees.length+' leftover job folders kept for inspection':'');
 const r=B.resources||{};$('lowmem').style.display=r.low_memory&&r.waiting?'block':'none';$('approve').textContent=B.approved?'Approved ✓ (click to withdraw)':'Approve specs & tests';$('cpfail').style.display=B.state==='checkpoint_failed'?'block':'none';$('cplog').textContent=B.checkpoint_log||'';
 $('w2stat').textContent='Up to '+B.llm_workers+' agents at once. '+(B.provider?'':'No AI provider configured: use copy/paste per job.');
 const t=$('jobs');t.replaceChildren(row(['File','Kind','Status','Tries','Agent / waiting on','']));
 for(const j of B.jobs||[]){const acts=el('span');if(['QUEUED','WAITING_MANUAL','CHECKING'].includes(j.status)&&j.kind!=='header')acts.append(btn('Copy prompt',async()=>{const r=await api('fleet/prompt',{id:j.id});await navigator.clipboard.writeText(r.prompt).catch(()=>{});sel=j.id;$('jobsel').textContent='Selected '+j.id+' (prompt copied)';say('Prompt copied. Paste the answer below.');},'sec'));
  if(j.status==='NEEDS_HUMAN')acts.append(btn('Retry',()=>api('fleet/retry',{id:j.id}),'sec'));
  if(j.status!=='INTEGRATED')acts.append(btn('Mark done',()=>api('fleet/set-status',{id:j.id,status:'INTEGRATED'}),'sec'));
  t.append(row([j.path,j.kind,el('span',j.status,'st '+j.status),String(j.attempts),j.agent||(j.waiting_on.length?'waits: '+j.waiting_on.join(', '):''),acts]));}}
function w1(){const s=B.workflow1||{stage:'idea'},box=$('w1');box.replaceChildren();
 const prompt=()=>{if(!s.prompt)return;box.append(el('p','Copy/paste mode: copy this prompt into any AI chat, then paste its answer below.'));box.append(btn('Copy prompt',async()=>{await navigator.clipboard.writeText(s.prompt);say('Prompt copied.');},'sec'));const ta=el('textarea');ta.placeholder="Paste the AI's answer";box.append(ta,btn('Use this answer',()=>api('w1/reply',{text:ta.value})));};
 if(s.stage==='idea'){const ta=el('textarea');ta.placeholder='e.g. a booking app for clinics where patients pick a slot and the clinic gets an SMS…';if(window._idea){ta.value=window._idea;window._idea='';}box.append(ta,btn('Turn into a brief',()=>api('w1/idea',{idea:ta.value})));if(s.last)box.append(el('p','Last plan written: '+s.last));}
 else if(s.stage==='brief'){box.append(el('p','Idea saved. Waiting for the brief.'));prompt();}
 else if(s.stage==='decide'){const b=s.brief;box.append(el('h2',b.title),el('p',b.problem+' → '+b.outcome));const ans={};
  for(const q of b.questions){const d=el('div',null,'q');d.append(el('strong',q.question),el('p',q.why_it_matters));const se=el('select');for(const o of q.options){const op=el('option',o.label+' — '+o.tradeoff);op.value=o.label;se.append(op);}se.value=q.recommended||q.options[0].label;ans[q.id]=se;d.append(se);box.append(d);}
  archCard(box,s);
  const fe=el('select');for(const [v,t] of [['htmx+js','Frontend: HTMX + light JavaScript (server renders pages)'],['spa-js','Frontend: JavaScript app (browser renders; lighter server)']]){const o=el('option',t);o.value=v;fe.append(o);}box.append(fe);
  box.append(btn('Plan the whole project',()=>api('w1/answers',{answers:Object.fromEntries(Object.entries(ans).map(([k,v])=>[k,v.value])),frontend:fe.value})));}
 else if(s.stage==='plan'){box.append(el('p','Decisions saved. Waiting for the project plan.'));if(s.errors)box.append(el('pre',s.errors));prompt();}
 else if(s.stage==='review'){const d=s.draft;box.append(el('p',d.modules.length+' modules, '+d.files.length+' files, '+(d.products||[]).length+' products.'));const t=el('table');t.append(row(['Module','Files','Uses']));for(const m of d.modules)t.append(row([m.id+' — '+(m.summary||''),String(d.files.filter(f=>f.module===m.id).length),(m.depends_on||[]).join(', ')]));box.append(t);
  box.append(btn('Write the project files',()=>api('w1/materialize',{}).then(r=>say('Wrote '+r.written+' project files to the batch. Next: Build → Queue specs.'))));}
 box.append(btn('Start over',()=>api('w1/reset',{}),'sec'));}
function archCard(box,s){const d=el('div',null,'q');d.append(el('strong','Architecture: '+(B.architecture||'default')));
 d.append(el('p','Default is a Rust modular monolith (Turso, loosely coupled MVC). Pick another template, or bring the architecture you discussed in another AI chat.'));
 const sel=el('select');for(const t of B.arch_templates||[]){const o=el('option',t.title);o.value=t.id;sel.append(o);}d.append(sel,btn('Use this template',()=>api('w1/arch',{template:sel.value}).then(r=>say('Architecture: '+r.title)),'sec'));
 d.append(el('p','Custom: 1) copy the prompt, 2) paste it into the chat where you discussed the architecture, 3) paste its answer here.'));
 d.append(btn('Copy architecture prompt',async()=>{const r=await api('w1/arch-prompt',{});await navigator.clipboard.writeText(r.prompt).catch(()=>{});say('Architecture prompt copied.');},'sec'));
 const ta=el('textarea');ta.placeholder="Paste the other chat's JSON answer";d.append(ta);
 const out=el('div');d.append(btn('Use pasted architecture',async()=>{const r=await api('w1/arch',{pasted:ta.value});say('Architecture: '+r.title);out.replaceChildren(el('pre',r.rules.join('\n')));
  if(r.proposed_checks.length){out.append(el('p','It proposes these check commands. They run on your computer, so approve only ones you trust:'));const boxes={};for(const c of r.proposed_checks){const l=el('label');const cb=el('input');cb.type='checkbox';cb.style.width='auto';boxes[c.name]=cb;l.append(cb,' '+c.name+': '+c.argv.join(' ')+(c.why?' — '+c.why:''));out.append(l);}
   out.append(btn('Approve ticked checks',()=>api('checks/approve',{names:Object.keys(boxes).filter(n=>boxes[n].checked)}).then(x=>say('Approved: '+x.approved.join(', ')))));}}),out);
 if((B.custom_checks||[]).length)d.append(el('p','Approved custom checks: '+B.custom_checks.join(', ')));box.append(d);}
function store(){const t=$('vers');t.replaceChildren(row(['Module','Version','Saved','']));for(const v of B.versions||[])t.append(row([v.module,'v'+v.version+(v.verified===0?' (accepted with waiver)':''),new Date(v.created*1000).toLocaleString()+(v.snapshot&&v.snapshot!=='saved'?' · readable copy: '+v.snapshot:''),btn('Restore this version',()=>api('fleet/restore',{module:v.module,version:v.version}).then(r=>say('Restored '+r.restored_files+' files, removed '+r.removed_files.length+' added later. It is in the batch: check, then accept.')),'sec')]));
 const p=$('prods');p.replaceChildren();for(const pr of (B.plan&&B.plan.products)||[])p.append(el('div',pr.id+': '+(pr.modules||[]).join(', ')),btn('Export '+pr.id,()=>api('fleet/package',{product:pr.id}).then(r=>say('Exported '+r.copied+' files ('+r.modules.join(', ')+') to '+r.path)),'sec'));}
function inbox(){const n=$('notes');n.replaceChildren();for(const x of B.inbox||[]){const d=el('div',null,'q');d.append(el('p',x.note),btn('Send to Workflow 1',async()=>{window._idea=x.note;document.querySelector('[data-t=w1]').click();},'sec'));n.append(d);}}
async function refresh(){B=await api('board');board();w2();w1();store();inbox();if(!$('msg').dataset.t){say('Ready.');$('msg').dataset.t=1;}}
document.querySelectorAll('[data-phase]').forEach(b=>b.onclick=()=>api('fleet/enqueue',{phase:b.dataset.phase}).then(r=>{say('Queued '+r.queued+' '+r.phase+' jobs.');return refresh();}).catch(e=>say(e.message)));
const act=(id,fn)=>$(id).onclick=()=>fn().then(refresh).catch(e=>say(e.message));
act('consent',()=>api('provider-consent',{enabled:$('consent').checked}));
act('mkcfg',()=>api('models/template',{}).then(r=>say('Created '+r.path+'. Edit it, then restart SpecFlow.')));
act('approve',()=>api('fleet/approve',{value:!B.approved}));act('start',()=>api('fleet/start',{}).then(()=>say('Agents started.')));act('pause',()=>api('fleet/pause',{}).then(()=>say('Pausing after current jobs.')));
act('checkpoint',()=>api('fleet/checkpoint',{}).then(r=>say('Whole-project check: '+r.state)));act('waive',()=>{const why=prompt('Accepting means merging KNOWN-FAILING code. Write the reason (it is recorded):');if(!why)return Promise.resolve();return api('fleet/accept',{waive:true,reason:why}).then(r=>say('Accepted '+r.accepted+' changes WITHOUT passing checks (waiver recorded with your reason).'))});
act('lowmem-go',()=>api('fleet/low-memory',{on:true}).then(()=>say('Running one check at a time despite low memory.')));
act('revert',()=>api('fleet/revert',{}).then(r=>say('Batch undone ('+r.reverted_files.length+' files).')));act('cont',()=>api('fleet/continue',{}));
act('accept',()=>api('fleet/accept',{}).then(r=>{const h=Object.entries(r.readable_history||{}).filter(([m,s])=>s!=='saved'&&s!=='off');say('Accepted '+r.accepted+' file changes into your project.'+(h.length?' Readable history: '+h.map(([m,s])=>m+' '+s).join('; '):''));}));act('sync',()=>api('fleet/sync',{}).then(()=>say('Batch synced with your project.')));
act('jobsend',async()=>{if(!sel)throw Error('Copy a job prompt first');const r=await api('fleet/reply',{id:sel,text:$('jobreply').value});say(r.ok?'Verified and integrated.':'Not accepted: '+r.log.split('\n').slice(-3).join(' '));if(r.ok){$('jobreply').value='';sel=null;}});
act('savenote',async()=>{await api('note',{note:$('note').value});$('note').value='';say('Saved to inbox.');});
act('scan',async()=>{const r=await api('adopt/scan',{});lastScan=r;const o=$('scanout');o.replaceChildren(el('h2','Already '+r.score_percent+'% aligned · '+r.files+' source files · modules: '+r.modules.join(', ')),el('p','Specs: '+r.specs.complete+' complete, '+r.specs.present+' present · Tests: '+r.tests+' · CodeDNA headers: '+r.codedna),el('p','Work to adopt: '+r.work.describe_jobs+' specs to write from code, '+r.work.chartest_jobs+' safety tests, '+r.work.header_jobs_zero_tokens+' headers (free). Estimated '+Math.round((r.work.estimated_input_tokens+r.work.estimated_output_tokens)/1000)+'k tokens'+(r.work.estimated_cost_usd!=null?' ≈ $'+r.work.estimated_cost_usd:'')+'.'));for(const n of r.notes)o.append(el('p','• '+n));o.append(el('p','Rebuildable junk: '+gb(r.junk.total_bytes)+'. See Versions & Storage to review and clean.'),btn('Import into SpecFlow',()=>api('adopt/apply',{}).then(x=>say('Imported '+x.files+' files; queued '+x.queued+' adoption jobs (headers already done). Next: Build → Run agents.'))));});
act('junk',async()=>{const r=await api('adopt/scan',{});const j=r.junk,o=$('junkout');o.replaceChildren(el('p','Rebuildable: '+gb(j.total_bytes)+' · Git history: '+gb(j.git_bytes)+' (kept).'));const checks={};
 for(const [g,v] of Object.entries(j.groups)){const lab=el('label');const c=el('input');c.type='checkbox';c.checked=v.default;c.style.width='auto';checks[g]=c;lab.append(c,' '+v.label+' — '+gb(v.bytes)+' in '+v.items.length+' folders');o.append(lab);const ul=el('pre',v.items.slice(0,12).map(i=>gb(i.bytes)+'  '+i.path).join('\n')+(v.items.length>12?'\n…':''));o.append(ul);}
 if(Object.keys(j.groups).length)o.append(btn('Delete the ticked groups',()=>api('adopt/clean',{token:j.token,groups:Object.keys(checks).filter(g=>checks[g].checked)}).then(x=>say('Freed '+gb(x.freed_bytes)+' ('+x.removed.length+' folders).'))));else o.append(el('p','Nothing to clean.'));});
refresh().catch(e=>say(e.message));setInterval(()=>refresh().catch(e=>say(e.message)),2000);
</script></html>'''
