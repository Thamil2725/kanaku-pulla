"""Small additive UI inside the existing research desk and host shell."""
import json
from html import escape
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException
from fastapi.responses import RedirectResponse

from .supplier_finder import SupplierFinder
from .supplier_sources import RUN_CAP, TOTAL_CAP

EXAMPLE = "Find 500 g of analytical-grade glucose with at least 99.5% purity, available for delivery to IIT Kanpur within seven days."


def e(value):
    return escape(str(value if value is not None else "Not specified"), quote=True)


def search_panel(finder):
    recent = ''.join(f'<li><a href="/research/suppliers/{e(r["id"])}">{e(r["raw"][:120])}</a></li>' for r in finder.store.recent())
    used = finder.store.usage()["reserved"]
    return f'''<section class="panel" id="supplier-finder"><div class="panel-head"><h2>Find laboratory suppliers</h2><span class="chip note">Live discovery</span></div>
<form class="panel-body" method="post" action="/research/suppliers" data-busy="Starting supplier search…">
<div class="field"><label for="supplier-query">What material do you need?</label><textarea id="supplier-query" name="query" maxlength="2000" required placeholder="{e(EXAMPLE)}" rows="3"></textarea></div>
<p class="hint">Describe the material, grade, purity, quantity, destination and deadline. We check real product pages and show evidence gaps. Discovery only: no orders or messages.</p>
<details><summary>Optional: supply product links</summary><div class="field"><label for="supplier-urls">Direct product URLs, one per line (up to six)</label><textarea id="supplier-urls" name="urls" rows="2" placeholder="https://supplier.example/product"></textarea></div><p class="hint">Uses Web Fetch directly and skips Web Search. Useful when search access or results are limited.</p></details>
<p class="hint">Budget: up to {RUN_CAP:g} existing Crustdata credits per search; {max(0,TOTAL_CAP-used):g} of {TOTAL_CAP:g} remain in this feature’s local demo allowance. Cached requests are reused. No billing changes or paid model fallback.</p>
<button class="btn">Find suppliers</button></form>
{('<div class="panel-body"><details><summary>Recent supplier searches</summary><ul>' + recent + '</ul></details></div>') if recent else ''}</section>'''


def result_card(result):
    p, identity = result["product"], result["identity"]
    fields = {"Grade":"grade","Purity / assay":"purity","Pack size":"pack_size","Price (as listed)":"price","Availability":"availability","Manufacturer":"manufacturer","Manufacturer / distributor statement":"supplier_role"}
    facts = ''.join(f'<dt>{label}</dt><dd>{e(p.get(key,{}).get("value") or "Not established")}</dd>' for label,key in fields.items())
    facts += f'<dt>Delivery</dt><dd>{e(result["delivery_status"].capitalize())}: {e(p["delivery"]["value"] or "No destination-specific delivery evidence")}</dd>'
    if result.get("pack_count"):
        facts += f'<dt>Quantity coverage</dt><dd>{e(result["pack_count"])} pack(s); stock and total price require confirmation</dd>'
    why = ''.join(f'<li>{e(x)}</li>' for x in result["reasons"])
    gaps = ''.join(f'<li>{e(x)}</li>' for x in result["missing"] + result["failures"])
    quotes = ''.join(f'<li><b>{e(k.replace("_"," ").title())}</b>: <q>{e(v["quote"])}</q></li>' for k,v in p.items() if isinstance(v,dict) and v.get("quote"))
    docs = ''.join(f'<li><a href="{e(url)}" target="_blank" rel="noopener noreferrer">{e(url)}</a></li>' for url in result.get("documents",[]))
    identity_html = (f'<p><b>Company identity:</b> {e(result["supplier"])} · Crustdata ID {e(identity.get("company_id"))}. {e(identity.get("note"))}</p><p class="hint">Source: <a href="https://docs.crustdata.com/api-reference/company-apis/identify-a-company-from-name-domain-id-or-profile-url">Crustdata Company Identify</a> · Retrieved {e(identity.get("retrieved_at"))}. Company profile observation date: not supplied.</p>' if identity.get("verified") else '<p>Company identity / official supplier website: not established.</p>')
    details = f'<details><summary>Supplier source record</summary><pre>{e(json.dumps(identity,indent=2,ensure_ascii=False))}</pre></details>' if identity else ''
    style = "ok" if result["classification"] == "Verified match" else "bad" if result["classification"] == "Non-compliant" else "hold"
    return f'''<article class="panel"><div class="panel-head"><h3>{e(result["supplier"])}</h3><span class="chip {style}">{e(result["classification"])}</span></div>
<div class="panel-body"><h4><a href="{e(p['url'])}" target="_blank" rel="noopener noreferrer">{e(p['name']['value'])}</a></h4>
<dl class="facts">{facts}</dl>{identity_html}
<p><b>Supporting checks</b></p><ul>{why or '<li>No completed checks yet.</li>'}</ul>
{('<p><b>Missing information / mismatch</b></p><ul>' + gaps + '</ul>') if gaps else ''}
<p class="hint">Evidence type: {e(result.get('evidence_type','product page'))}.</p><details><summary>Product evidence and source quotations</summary><p><a href="{e(p['url'])}" target="_blank" rel="noopener noreferrer">Product link</a> · Retrieved {e(result['retrieved_at'])}. Page publication / update date not established.</p><p>{e(('Crustdata Web Search query: ' + result['search_query']) if result.get('search_query') else 'Quotes checked against the fetched product page.')}</p><ul>{quotes}</ul></details>
{('<details><summary>Linked quality documents (contents not checked)</summary><ul>' + docs + '</ul><p class="hint">A linked document alone is not proof of certification.</p></details>') if docs else '<p class="hint">No CoA / SDS / technical datasheet links were extracted.</p>'}{details}</div></article>'''


def mount_supplier_finder(app, shell, *, data_dir, key_loader, reader=None):
    finder = SupplierFinder(data_dir / "suppliers.db",key_loader,reader)
    app.state.supplier_finder = finder
    router = APIRouter()

    @router.post("/research/suppliers")
    def submit(background_tasks: BackgroundTasks, query: str = Form(...), urls: str = Form("")):
        try:
            rid = finder.submit(query,urls)
        except ValueError as exc:
            return RedirectResponse("/research?error=" + quote(str(exc)),status_code=303)
        background_tasks.add_task(finder.run,rid)
        return RedirectResponse(f"/research/suppliers/{rid}",status_code=303)

    def get_run(rid):
        try:
            return finder.store.get(rid)
        except KeyError as exc:
            raise HTTPException(404,"Supplier search not found") from exc

    @router.get("/research/suppliers/{rid}/data")
    def data(rid: str):
        return get_run(rid)

    @router.post("/research/suppliers/{rid}/resume")
    def resume(rid: str, background_tasks: BackgroundTasks):
        get_run(rid)
        background_tasks.add_task(finder.run,rid)
        return RedirectResponse(f"/research/suppliers/{rid}",status_code=303)

    @router.get("/research/suppliers/{rid}")
    def detail(rid: str):
        run = get_run(rid)
        state = run["state"]
        req = state["requirements"]
        fields = {"Product":"product","Grade":"grade","Minimum purity (%)":"minimum_purity","Total quantity":"quantity","Requested pack size":"pack_size","Destination":"destination","Deadline (calendar days)":"delivery_days"}
        facts = ''.join(f'<dt>{label}</dt><dd>{e(req.get(key))}</dd>' for label,key in fields.items())
        facts += f'<dt>Additional constraints</dt><dd>{e("; ".join(req.get("other_constraints",[])) or "None extracted")}</dd>'
        requirements = f'<section class="panel"><div class="panel-head"><h2>Extracted requirements</h2></div><div class="panel-body"><dl class="facts">{facts}</dl><p class="hint">Parsed from your request. If a field is wrong, <a href="/research#supplier-finder">refine the search</a>.</p></div></section>'
        groups = []
        for label,classification in [("Recommended suppliers","Verified match"),("Potential matches — confirm missing evidence","Potential match — evidence missing"),("Non-compliant products","Non-compliant")]:
            entries = [r for r in state.get("results",[]) if r["classification"] == classification]
            if classification == "Verified match" or entries:
                groups.append(f'<h2>{label} ({len(entries)})</h2>' + (''.join(result_card(r) for r in entries) or '<div class="notice hold">No supplier has verified evidence for every requested requirement. Review potential matches below; delivery and missing specifications are not assumed.</div>'))
        warnings = ''.join(f'<li>{e(w)}</li>' for w in state.get("warnings",[]))
        usage = state.get("usage",{})
        budget = f'<p class="hint">Reported API credits for this run: {e(usage.get("reported_credits",0))}; calls without usage headers: {e(usage.get("unreported_calls",0))}. Budget reserved: {e(usage.get("reserved",0))}/{RUN_CAP:g}. Cache hits: {e(state.get("cache_hits",0))}. Up to 3 searches, 6 pages and 3 basic company enrichments. No new paid model provider is used.</p>'
        active = state["status"] in ("queued","running")
        progress = f'<div class="notice note" role="status" aria-live="polite">{e(state["progress"])}</div>'
        if active:
            progress += '<p class="hint">Source checks and the free model can take a few minutes. This page refreshes automatically.</p><script>setTimeout(()=>location.reload(),3000)</script>'
        if active or state["status"] == "stopped":
            progress += f'<details><summary>Interrupted search?</summary><form method="post" action="/research/suppliers/{e(rid)}/resume"><p class="hint">Continue from cached evidence. Failed or uncertain paid API calls are not repeated.</p><button class="btn btn-line">Continue cached search</button></form></details>'
        body = f'<div class="page-head"><p class="eyebrow"><a href="/research">Research desk</a> / Supplier finder</p><h1>Laboratory supplier matches</h1><p class="lede">{e(run["raw"])}</p></div>{progress}{requirements}'
        if warnings:
            body += f'<div class="notice hold"><b>Source limitations</b><ul>{warnings}</ul></div>'
        body += ''.join(groups) + budget + '<p class="hint">Maximum five distinct supplier records. Ranked by technical compliance, supplier identity, delivery and evidence. Prices are shown as sourced; taxes, shipping and availability are not inferred. No orders or external messages are sent.</p>'
        return shell("Supplier finder",body,active="research")

    app.include_router(router)
    return finder
