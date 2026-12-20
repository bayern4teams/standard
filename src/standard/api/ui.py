"""The browser console (P3-S13 (6)) — Jinja server-rendered pages + token-gated JSON reads.

Server-rendered with Jinja2, one nav, tables with counts, errors one line with a Fix, and
the one-line token form the spec requires (the token is remembered in localStorage). No
build step and no remote assets: the JavaScript is the small inline block below and the CSS
is plain. Pages themselves carry no data — every value comes from the `/api/ui/*` reads,
which are token-gated like the rest of `/api/*` — so the shell may load freely and still
leak nothing. Mutations go through the task-(4) `/api/mutate/*` challenge endpoints.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jinja2 import Template
from psycopg.rows import dict_row

from standard.config import Settings

PAGES = (
    ("/ui/", "dashboard", "std console — dashboard"),
    ("/ui/sources", "sources", "std console — sources"),
    ("/ui/runs", "runs", "std console — profile runs"),
    ("/ui/bindings", "bindings", "std console — bindings"),
    ("/ui/refdata", "refdata", "std console — refdata / model / policy"),
    ("/ui/env", "env", "std console — .env"),
    ("/ui/audit", "audit", "std console — audit trail"),
)

SHELL = Template(
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{{ title }}</title><style>
body{font:14px/1.5 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#182029}
header{background:#182029;color:#fff;padding:10px 18px}
header a{color:#cfe3ff;margin-right:14px;text-decoration:none}
main{max-width:1080px;margin:18px auto;padding:0 14px}
table{border-collapse:collapse;width:100%;background:#fff}
th,td{border:1px solid #d7dce2;padding:4px 8px;text-align:left}
th{background:#eef1f5}
.count{color:#48566a;font-weight:600;margin:8px 0}
.err{color:#b00020;white-space:pre-line;margin:8px 0}
input[type=text],textarea{font:13px ui-monospace,monospace;padding:4px}
#token-box{margin:10px 0;padding:10px;background:#fff;border:1px solid #d7dce2}
pre{background:#fff;border:1px solid #d7dce2;padding:10px;overflow:auto}
button{padding:3px 10px;margin-left:6px}
</style></head><body>
<header>std console <span id="nav">
{% for p, name, _ in pages %}<a href="{{ p }}">{{ name }}</a>{% endfor %}</span></header>
<main>
<div id="token-box">installation token:
<input type="text" id="tok" size="40"><button onclick="tok()">save</button></div>
<h2>{{ title }}</h2>
<div id="mount"></div>
</main>
<script>
const T=()=>localStorage.getItem('std-token')||'';
function tok(){const v=document.getElementById('tok').value.trim();
 if(!v){const m='Fix: paste the installation token (the owner prints it with `std console token`).';
  show_err(m);return;}
 localStorage.setItem('std-token',v);if(T())document.getElementById('token-box').style.display='none';load();}
function show_err(t){document.getElementById('mount').innerHTML='<div class="err">'+t+'</div>';}
async function api(path,opt){const o=opt||{};
 o.headers={'Authorization':'Bearer '+T(),'Content-Type':'application/json'};
 const r=await fetch(path,o);
 if(r.status===401){document.getElementById('token-box').style.display='block';
  throw new Error('401 Fix: type the installation token (`std console token`).');}
 return r;}
function esc(s){return String(s).replace(/[&<>"]/g,
 c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function table(rows,cols){if(!rows.length)return '<p class="count">0 rows</p>';
 return '<table><tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr>'+
 rows.map(r=>'<tr>'+cols.map(c=>'<td>'+esc(r[c]===null?'':r[c])+'</td>').join('')+'</tr>').join('')+'</table>';}
function load(){/*page-specific body below*/}
</script>
<script>{{ page_js }}</script>
</body></html>
"""
)

# page scripts: minimal vanilla JS over the JSON reads + the task-(4) challenge flow
PAGE_JS = {
    "dashboard": """async function load(){try{const d=await (await api('/api/ui/dashboard')).json();
 document.getElementById('mount').innerHTML='<pre>'+esc(d.out)+'</pre>';}catch(e){show_err(e.message);}}
if(T())document.getElementById('token-box').style.display='none';load();""",
    "sources": """async function load(){try{const d=await (await api('/api/ui/sources')).json();
 document.getElementById('mount').innerHTML='<p class="count">'+d.count+' databases</p>'+
 table(d.rows,['name','kind','write_mode_detected','write_mode']);}catch(e){show_err(e.message);}}
if(T())document.getElementById('token-box').style.display='none';load();""",
    "runs": """async function load(){try{const d=await (await api('/api/ui/runs')).json();
 document.getElementById('mount').innerHTML='<p class="count">'+d.count+' runs</p>'+
 table(d.rows,['run_id','db','status','started_at','finished_at'])+
 '<p>columns of a run: <input type="text" id="rid" size="6">' +
 '<button onclick="cols()">show</button></p><div id="cols"></div>';
 }catch(e){show_err(e.message);}}
async function cols(){const url='/api/ui/run?id='+document.getElementById('rid').value;
 try{const d=await (await api(url)).json();
 document.getElementById('cols').innerHTML='<p class="count">'+d.count+' columns</p>'+
 table(d.rows,['column','data_type','row_count','distinct_count','null_count','blank_count']);
 }catch(e){show_err(e.message);}}
if(T())document.getElementById('token-box').style.display='none';load();""",
    "bindings": """let STATUS='suggested';
async function load(){try{const d=await (await api('/api/ui/bindings?status='+STATUS)).json();
 document.getElementById('mount').innerHTML=
 '<p class="count"><b>'+d.count+'</b> '+STATUS+' bindings</p>'+
 ['suggested','confirmed','rejected']
 .map(s=>'<button onclick="go(\\''+s+'\\')">'+s+'</button>').join('')+
 table(d.rows,['binding_id','column','entity_type','value_format'])+
 '<h3>owner actions</h3><div id="act"></div>'+
 '<textarea id="man" rows="5" cols="90" '+
  'placeholder="batch manifest: [{binding_id,entity_type,format}, ...]"></textarea>'+
 '<button onclick="batch()">confirm batch</button>';
 window.ROWS=d.rows;}catch(e){show_err(e.message);}}
function go(s){STATUS=s;load();}
async function challenge(path,body){const first=await api(path,{});
 const ch=(await first.json()).challenge;
 const typed=window.prompt('Type exactly to confirm:\\n\\n'+ch);
 if(typed===null){show_err('abandoned — nothing was changed.');return;}
 body.challenge=typed;const r=await api(path,{method:'POST',body:JSON.stringify(body)});
 const j=await r.json();if(r.status!==200){
  show_err(j.error||'refused — nothing was changed.');return;}
 show_ok(j.out||'done');load();}
function show_ok(t){document.getElementById('act').innerHTML='<p>'+esc(t)+'</p>';}
function confirm_binding(id,type,fmt){challenge('/api/mutate/binding-confirm',
 {binding_id:id,entity_type:type||'organization',format:fmt,actor:localStorage.getItem('std-actor')||'owner'});}
function reject_binding(id){const reason=window.prompt('reason?')||'';
 challenge('/api/mutate/binding-reject',{binding_id:id,reason:reason,actor:'owner'});}
async function batch(){try{const first=await api('/api/mutate/binding-confirm-batch',{});
 }catch(e){return show_err(e.message);}
 const man=document.getElementById('man').value;
 const f=await api('/api/mutate/binding-confirm-batch',{method:'POST',
  body:JSON.stringify({manifest:man,actor:'owner'})});
 const fj=await f.json();if(!fj.challenge)return show_err(fj.error||'no challenge');
 const typed=window.prompt('Type exactly to confirm the whole batch:\\n\\n'+fj.challenge);
 if(typed===null)return show_err('abandoned — nothing was changed.');
 const r=await api('/api/mutate/binding-confirm-batch',{method:'POST',
  body:JSON.stringify({manifest:man,actor:'owner',challenge:typed})});
 const j=await r.json();if(r.status!==200)return show_err(j.error||'refused');
 show_ok((j.out||'done'));load();}
if(T())document.getElementById('token-box').style.display='none';load();""",
    "refdata": """async function load(){try{const d=await (await api('/api/ui/status')).json();
 document.getElementById('mount').innerHTML=
 '<p class="count">'+d.entity_types+' entity types · '+d.vocab_approved+' approved vocab files · '+
 d.models+' models · '+d.policies+' policies</p>'+table(d.rows,['kind','detail']);
 }catch(e){show_err(e.message);}}
if(T())document.getElementById('token-box').style.display='none';load();""",
    "env": """async function load(){try{const d=await (await api('/api/env')).json();
 document.getElementById('mount').innerHTML='<p class="count">.env mode '+d.mode+'</p>'+
 '<table><tr><th>key</th><th>set</th><th>value</th><th>edit</th></tr>'+
 d.rows.map(r=>'<tr><td>'+r.key+'</td><td>'+(r.set?'yes':'no')+'</td><td>'+esc(r.shown)+
 '</td><td><input type="text" id="v_'+r.key+'" size="30">'+
 '<button onclick="setkey(\\''+r.key+'\\')">set</button></td></tr>').join('')+'</table>';
 }catch(e){show_err(e.message);}}
async function setkey(k){const v=document.getElementById('v_'+k).value;
 const r=await api('/api/env',{method:'POST',body:JSON.stringify({key:k,value:v,actor:'owner'})});
 const j=await r.json();if(r.status!==200)return show_err(j.error||'refused');
 if(!j.recorded){show_err('written; the audit event could not be recorded. '+
 'Fix: check STD_WORK_URL.');return;}
 load();}
if(T())document.getElementById('token-box').style.display='none';load();""",
    "audit": """async function load(){try{const d=await (await api('/api/ui/audit')).json();
 document.getElementById('mount').innerHTML=
 '<p class="count">'+d.count+' events (newest first)</p>'+
 table(d.rows,['event_id','action','actor','subject_kind','subject_id']);
 }catch(e){show_err(e.message);}}
if(T())document.getElementById('token-box').style.display='none';load();""",
}


def _settings() -> Settings:
    return Settings()


def _work(settings: Settings) -> psycopg.Connection[Any]:
    return psycopg.connect(settings.std_work_url.get_secret_value())


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return str(value)
    return value


def _rows(conn: psycopg.Connection[Any], sql: str, args: list[Any]) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        fetched = cur.execute(sql, args).fetchall()
    return [{k: _jsonable(v) for k, v in row.items()} for row in fetched]


BINDINGS_SQL = (
    "SELECT b.binding_id, b.table_name || '.' || b.column_name AS column,"
    " b.entity_type, b.value_format, b.status, d.name AS db"
    " FROM work.source_binding b JOIN work.source_db d USING (db_id)"
    " WHERE b.status = %s ORDER BY b.binding_id"
)


def register_ui(app: FastAPI) -> None:
    """The console pages and the `/api/ui/*` reads behind the token."""

    @app.get("/", include_in_schema=False)
    def ui_root() -> RedirectResponse:
        return RedirectResponse("/ui/dashboard")

    for path, name, title in PAGES:

        def make(name: str = name, title: str = title) -> Any:
            def page() -> HTMLResponse:
                html = SHELL.render(title=title, pages=PAGES, page_js=PAGE_JS[name])
                return HTMLResponse(html)

            page.__name__ = f"ui_{name}"
            return page

        app.get(path, name=name, include_in_schema=False)(make())

    @app.get("/api/ui/dashboard", summary="the `std doctor` one-pager")
    def ui_dashboard() -> JSONResponse:
        from standard.api.app import _run  # the in-process CLI runner (no second logic)

        code, out, err, _usage = _run(["doctor"])
        return JSONResponse({"code": code, "out": (out + err).strip()})

    @app.get("/api/ui/bindings", summary="binding list by status (counts + rows)")
    def ui_bindings(status: str = "suggested") -> JSONResponse:
        try:
            with _work(_settings()) as work:
                rows = _rows(work, BINDINGS_SQL, [status])
            return JSONResponse({"count": len(rows), "rows": rows})
        except Exception as exc:
            return JSONResponse(status_code=400, content={"error": str(exc).splitlines()[0]})

    @app.get("/api/ui/binding", summary="one binding: profile stats + top observed values")
    def ui_binding(id: int) -> JSONResponse:  # noqa: A002
        try:
            with _work(_settings()) as work:
                found = _rows(
                    work,
                    "SELECT b.binding_id, b.table_name || '.' || b.column_name AS column,"
                    " b.entity_type, b.value_format, b.status, d.name AS db"
                    " FROM work.source_binding b JOIN work.source_db d USING (db_id)"
                    " WHERE b.binding_id = %s",
                    [id],
                )
                binding = found[0] if found else None
                if binding is None:
                    return JSONResponse(
                        status_code=400,
                        content={"error": f"no binding {id}. Fix: pick one from the bindings page"},
                    )
                stats = _rows(
                    work,
                    "SELECT p.* FROM work.profile_column p JOIN work.profile_run r USING (run_id)"
                    " JOIN work.source_db d USING (db_id)"
                    " JOIN work.source_binding b ON b.db_id = d.db_id"
                    "   AND b.schema_name = p.schema_name AND b.table_name = p.table_name"
                    "   AND b.column_name = p.column_name"
                    " WHERE b.binding_id = %s ORDER BY r.run_id DESC LIMIT 1",
                    [id],
                )
                values = _rows(
                    work,
                    "SELECT norm_value, display_value, occurrences FROM work.observed_value"
                    " WHERE binding_id = %s ORDER BY occurrences DESC LIMIT 10",
                    [id],
                )
            return JSONResponse(
                {
                    "binding": _jsonable_row(binding),
                    "stats": stats[0] if stats else {},
                    "values": values,
                }
            )
        except Exception as exc:
            return JSONResponse(status_code=400, content={"error": str(exc).splitlines()[0]})

    @app.get("/api/ui/sources", summary="input databases and write modes")
    def ui_sources() -> JSONResponse:
        with _work(_settings()) as work:
            rows = _rows(
                work,
                "SELECT name, kind, write_mode_detected, write_mode"
                " FROM work.source_db ORDER BY name",
                [],
            )
        return JSONResponse({"count": len(rows), "rows": rows})

    @app.get("/api/ui/runs", summary="profile runs")
    def ui_runs() -> JSONResponse:
        with _work(_settings()) as work:
            rows = _rows(
                work,
                "SELECT r.run_id, d.name AS db, r.status, r.started_at, r.finished_at"
                " FROM work.profile_run r JOIN work.source_db d USING (db_id)"
                " ORDER BY r.run_id DESC",
                [],
            )
        return JSONResponse({"count": len(rows), "rows": rows})

    @app.get("/api/ui/run", summary="the column stats of one profile run")
    def ui_run(id: int) -> JSONResponse:  # noqa: A002
        with _work(_settings()) as work:
            rows = _rows(
                work,
                "SELECT table_name || '.' || column_name AS column, data_type, row_count,"
                " distinct_count, null_count, blank_count"
                " FROM work.profile_column WHERE run_id = %s"
                " ORDER BY table_name, column_name",
                [id],
            )
        return JSONResponse({"count": len(rows), "rows": rows})

    @app.get("/api/ui/status", summary="refdata / vocab / model / policy counts")
    def ui_status() -> JSONResponse:
        settings = _settings()
        with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
            entity_row = ref.execute("SELECT count(*) FROM ref.entity_type").fetchone()
        with _work(settings) as work:
            vocab_row = work.execute(
                "SELECT count(DISTINCT subject_id) FROM work.decision_event"
                " WHERE action = 'vocab.approve'"
            ).fetchone()
            model_row = work.execute("SELECT count(*) FROM work.model").fetchone()
            policies = _rows(
                work,
                "SELECT entity_type, version, enabled_tiers::text AS tiers"
                " FROM work.match_policy ORDER BY entity_type",
                [],
            )
            model_rows = _rows(
                work, "SELECT model_key, role, family FROM work.model ORDER BY model_key", []
            )
        detail_rows = [
            {"kind": "model", "detail": f"{m['model_key']} ({m['role']}, {m['family']})"}
            for m in model_rows
        ] + [
            {"kind": "policy", "detail": f"{p['entity_type']} v{p['version']} tiers {p['tiers']}"}
            for p in policies
        ]
        return JSONResponse(
            {
                "entity_types": int(entity_row[0]) if entity_row else 0,
                "vocab_approved": int(vocab_row[0]) if vocab_row else 0,
                "models": int(model_row[0]) if model_row else 0,
                "policies": len(policies),
                "rows": detail_rows,
            }
        )

    @app.get("/api/ui/audit", summary="the last decision events (newest first)")
    def ui_audit(limit: int = 50) -> JSONResponse:
        with _work(_settings()) as work:
            rows = _rows(
                work,
                "SELECT event_id, actor, actor_type, action, subject_kind, subject_id, reason,"
                " at AS decided_at FROM work.decision_event ORDER BY event_id DESC LIMIT %s",
                [max(1, min(limit, 500))],
            )
        return JSONResponse({"count": len(rows), "rows": rows})


def _jsonable_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _jsonable(v) for k, v in row.items() if k not in ("db",)}
