"""All supplier-finder tests are offline: no real credits or model calls."""
import json
import sqlite3

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from diligence_core.supplier_rules import (Fact, Product, Requirements, Products, parse_requirements,
    purity_number, evaluate, measure, rank_and_deduplicate, validate_product, safe_url)
from diligence_core.supplier_sources import CrustSources, SourceStore, SourceUnavailable, resolve_companies
from diligence_core.supplier_finder import SupplierFinder
from diligence_core.supplier_ui import EXAMPLE, mount_supplier_finder


def fact(value):
    return Fact(value=value,quote=value)


def product(url="https://supplier.example/glucose", purity="99.8%", grade="Analytical reagent", pack="500 g"):
    return Product(url=url,name=fact("Glucose"),grade=fact(grade),purity=fact(purity),pack_size=fact(pack))


IDENTITY = {"verified":True,"company_id":42,"name":"Supplier"}


def test_natural_language_requirements():
    r = parse_requirements(EXAMPLE)
    assert r.product == "glucose"
    assert r.grade == "analytical" and r.minimum_purity == 99.5
    assert measure(r.quantity) == (500,"g") and r.pack_size is None
    assert r.destination == "IIT Kanpur" and r.delivery_days == 7
    r = parse_requirements("Find 1 kg of glucose with minimum 99% purity in packs of 250 g")
    assert measure(r.pack_size) == (250,"g")


@pytest.mark.parametrize("purity,classification", [("99.8%","Verified match"),("99.4%","Non-compliant"),("","Potential match — evidence missing")])
def test_purity_threshold_and_missing(purity,classification):
    result = evaluate(product(purity=purity),Requirements(product="glucose",minimum_purity=99.5),IDENTITY)
    assert result["classification"] == classification


def test_purity_range_uses_lower_bound_and_not_impurities():
    assert purity_number("99.0–100.5%") == 99.0
    assert purity_number("Moisture 0.05%") is None
    assert purity_number("Purity at most 99.5%") is None


@pytest.mark.parametrize("grade,expected",[("AR",True),("analytical grade",True),("ACS",False),("HPLC",False),("",None)])
def test_grade_requires_evidence_not_assumed_equivalence(grade,expected):
    assert evaluate(product(grade=grade),Requirements(product="glucose",grade="analytical"),IDENTITY)["checks"]["grade"] is expected


def test_quantity_unit_conversion_pack_count_and_exact_pack_constraint():
    r = Requirements(product="glucose",quantity="1 kg")
    result = evaluate(product(pack="250 g"),r,IDENTITY)
    assert result["pack_count"] == 4 and result["checks"]["quantity"] is True
    r.pack_size = "500 g"
    assert evaluate(product(pack="250 g"),r,IDENTITY)["classification"] == "Non-compliant"
    assert evaluate(product(pack="500 ml"),r,IDENTITY)["checks"]["quantity"] is False
    assert evaluate(product(pack=""),r,IDENTITY)["checks"]["quantity"] is None


def test_delivery_is_never_invented_from_stock_or_estimate():
    r = Requirements(product="glucose",destination="IIT Kanpur",delivery_days=7)
    p = product()
    assert evaluate(p,r,IDENTITY)["delivery_status"] == "unknown"
    p.delivery = fact("Estimated delivery to IIT Kanpur within 5 days")
    assert evaluate(p,r,IDENTITY)["classification"].startswith("Potential")
    p.delivery = fact("Guaranteed delivery to IIT Kanpur within 5 calendar days")
    assert evaluate(p,r,IDENTITY)["classification"] == "Verified match"
    p.delivery = fact("Guaranteed delivery to IIT Kanpur within 10 days")
    assert evaluate(p,r,IDENTITY)["classification"] == "Non-compliant"
    p.delivery = fact("Guaranteed delivery to IIT Kanpur within 5 business days")
    assert evaluate(p,r,IDENTITY)["classification"].startswith("Potential")
    p.delivery = fact("In stock, dispatch within 2 days")
    assert evaluate(p,r,IDENTITY)["classification"].startswith("Potential")


def test_fabricated_values_or_quotes_do_not_become_evidence():
    p = product()
    p.purity = Fact(value="99.8%",quote="Purity unknown")
    p.grade = Fact(value="AR",quote="This quote is not on the page")
    validated = validate_product(p,"Glucose\nPurity unknown\n500 g")
    assert not validated.purity.value and not validated.grade.value


def test_company_aliases_merge_by_id_not_name_and_ranking_caps_five():
    raw = [{"matched_on":d,"matches":[{"confidence_score":1,"company_data":{"crustdata_company_id":42,"basic_info":{"name":"Supplier","primary_domain":d}}}]} for d in ["one.example","two.example"]]
    identities = resolve_companies(raw,["one.example","two.example"])
    r = Requirements(product="glucose",minimum_purity=99.5)
    rows = [evaluate(product(url="https://one.example/g",purity="99%"),r,identities["one.example"]),evaluate(product(url="https://two.example/g"),r,identities["two.example"])]
    for i in range(10):
        rows.append(evaluate(product(url=f"https://s{i}.example/g",purity=""),r,{"company_id":100+i,"name":"Supplier","verified":True}))
    ranked = rank_and_deduplicate(rows)
    assert len(ranked) == 5 and ranked[0]["classification"] == "Verified match"
    assert sum(x["identity"]["company_id"] == 42 for x in ranked) == 1


def test_ambiguous_identity_remains_unverified():
    data = [{"matched_on":"a.example","matches":[{"company_data":{"crustdata_company_id":1}},{"company_data":{"crustdata_company_id":2}}]}]
    assert resolve_companies(data,["a.example"]) == {}


@pytest.mark.parametrize("url",["http://127.0.0.1/", "http://169.254.169.254/", "file:///secret", "javascript:alert(1)", "https://user:pass@example.com/", "http://x.local/"])
def test_private_or_unsafe_source_urls_rejected(url):
    assert not safe_url(url)


def source(tmp_path, handler, rid="test"):
    store = SourceStore(tmp_path / "suppliers.db")
    s = CrustSources(store,"fake-test-key",rid,transport=httpx.MockTransport(handler),sleep=lambda _:None)
    s.permissions = {p:{"status":"enabled","base_credits":cost,"effective_rate_limit_rpm":10} for p,cost in [("/web/search/live",1),("/web/enrich/live",1),("/company/identify",0),("/company/enrich",2)]}
    return s


def test_cache_persists_across_restarts_and_records_real_header(tmp_path):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={"success":True,"results":[]},headers={"x-credits-used":"1"})
    s = source(tmp_path,handler)
    s.post("/web/search/live",{"query":"glucose"})
    s.close()
    restarted = source(tmp_path,handler,"another-run")
    restarted.post("/web/search/live",{"query":"glucose"})
    assert len(calls) == 1 and restarted.cache_hits == 1
    assert restarted.store.usage()["reported_credits"] == 1


@pytest.mark.parametrize("status",[403,429,500])
def test_api_failures_are_not_retried_or_charged_twice(tmp_path,status):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status,json={"error":"provider failed"})
    s = source(tmp_path,handler)
    for _ in range(2):
        with pytest.raises(SourceUnavailable):
            s.post("/web/search/live",{"query":"glucose"})
    assert len(calls) == 1 and s.store.usage()["unreported_calls"] == 1


def test_unknown_charge_after_timeout_is_reserved_and_not_repeated(tmp_path):
    calls = []
    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("timeout",request=request)
    s = source(tmp_path,handler)
    for _ in range(2):
        with pytest.raises(SourceUnavailable):
            s.post("/web/search/live",{"query":"glucose"})
    assert len(calls) == 1 and s.store.usage()["reserved"] == 1


def test_per_run_call_cap_and_feature_credit_cap(tmp_path):
    s = source(tmp_path,lambda request:httpx.Response(200,json={"results":[]}))
    for i in range(3):
        s.post("/web/search/live",{"query":str(i)})
    with pytest.raises(SourceUnavailable,match="cap"):
        s.post("/web/search/live",{"query":"fourth"})
    with s.store.connect() as c:
        c.execute("UPDATE finder_cache SET reserved=20")
    t = source(tmp_path,lambda request:pytest.fail("must not spend"),"next")
    with pytest.raises(SourceUnavailable,match="cap"):
        t.post("/web/enrich/live",{"urls":["https://supplier.example/g"]})


def test_low_balance_or_disabled_fetch_prevents_paid_calls(tmp_path):
    calls = []
    def handler(request):
        calls.append(request.method)
        return httpx.Response(200,json={"account":{"credits":10}})
    s = source(tmp_path,handler)
    with pytest.raises(SourceUnavailable,match="Credit protection"):
        s.preflight()
    assert calls == ["GET"]


def test_end_to_end_mocked_and_resubmission_reuses_job(tmp_path):
    from diligence_core.supplier_rules import fallback_product
    calls = []
    def handler(request):
        calls.append(request.url.path)
        path = request.url.path
        if path == "/account/credits":
            return httpx.Response(200,json={"account":{"credits":15000}})
        if path == "/account/endpoints":
            endpoint = request.url.params["path"]
            return httpx.Response(200,json={"endpoints":[{"path":endpoint,"status":"enabled","base_credits":0 if endpoint.endswith("identify") else 2 if endpoint.endswith("enrich") else 1}]})
        if path == "/web/search/live":
            return httpx.Response(200,json={"results":[{"url":"https://supplier.example/glucose","title":"Glucose analytical reagent 99.8% 500 g"}]},headers={"x-credits-used":"1"})
        if path == "/web/enrich/live":
            return httpx.Response(200,json=[{"url":"https://supplier.example/glucose","success":True,"content":"<h1>Glucose analytical reagent 99.8% 500 g</h1>"}],headers={"x-credits-used":"1"})
        if path in ("/company/identify","/company/enrich"):
            if path.endswith("enrich"):
                assert json.loads(request.content)["crustdata_company_ids"] == [42]
            return httpx.Response(200,json=[{"matched_on":"supplier.example","matches":[{"confidence_score":1,"company_data":{"crustdata_company_id":42,"basic_info":{"name":"Supplier","primary_domain":"supplier.example"}}}]}],headers={"x-credits-used":"0" if path.endswith("identify") else "2"})
        pytest.fail(path)
    app = FastAPI()
    f = mount_supplier_finder(app,lambda title,body,**kw:HTMLResponse(body),data_dir=tmp_path,key_loader=lambda:"fake")
    f.source_factory = lambda store,key,rid:CrustSources(store,key,rid,transport=httpx.MockTransport(handler),sleep=lambda _:None)
    client = TestClient(app)
    response = client.post("/research/suppliers",data={"query":EXAMPLE})
    assert response.status_code == 200 and "Potential matches" in response.text and "IIT Kanpur" in response.text
    assert "Recommended suppliers (0)" in response.text
    count = len(calls)
    again = client.post("/research/suppliers",data={"query":EXAMPLE})
    assert again.url == response.url and len(calls) == count
    data = client.get(str(response.url.path) + "/data").json()
    assert data["state"]["usage"]["reported_credits"] == 6


def test_shared_model_route_never_falls_back_to_paid_provider(monkeypatch):
    from kanaku_pulla import config,llm
    from kanaku_pulla.research_bridge import supplier_reader
    monkeypatch.setattr(config,"llm_providers",lambda:["openrouter","claude"])
    monkeypatch.setattr(llm,"structured",lambda *args:pytest.fail("must not use paid fallback"))
    with pytest.raises(RuntimeError,match="free-only"):
        supplier_reader("system","input",Requirements)


def test_explicit_constraints_survive_incomplete_model_reading(tmp_path):
    def reader(system,raw,schema):
        return Requirements(product="glucose",quantity="500 g"),"mock"
    f = SupplierFinder(tmp_path / "suppliers.db",lambda:"",reader)
    rid = f.submit(EXAMPLE)
    f.run(rid)  # Empty key stops before network I/O.
    req = f.store.get(rid)["state"]["requirements"]
    assert req["minimum_purity"] == 99.5 and req["destination"] == "IIT Kanpur"
    assert req["delivery_days"] == 7


def test_comparable_price_is_last_ranking_tiebreak():
    p1,p2 = product("https://one.example/g"),product("https://two.example/g")
    p1.price,p2.price = fact("INR 1000"),fact("INR 500")
    req = Requirements(product="glucose")
    rows = [evaluate(p1,req,dict(IDENTITY,company_id=1)),evaluate(p2,req,dict(IDENTITY,company_id=2))]
    assert rank_and_deduplicate(rows)[0]["identity"]["company_id"] == 2


def test_search_redirect_never_receives_crustdata_key(tmp_path,monkeypatch):
    calls = []
    def get(url,**kwargs):
        calls.append(kwargs)
        assert "headers" not in kwargs and kwargs["follow_redirects"] is False
        return httpx.Response(302,headers={"location":"https://supplier.example/g?utm_source=search"})
    monkeypatch.setattr(httpx,"get",get)
    s = source(tmp_path,lambda request:pytest.fail("no Crustdata request"))
    url = "https://www.google.com/goto?url=opaque"
    assert s.resolve_search_url(url) == "https://supplier.example/g"
    assert s.resolve_search_url(url) == "https://supplier.example/g"
    assert len(calls) == 1


def test_analytical_standard_is_not_automatically_analytical_reagent():
    assert evaluate(product(grade="analytical standard"),Requirements(product="glucose",grade="analytical"),IDENTITY)["classification"] == "Non-compliant"


def test_unavailable_stock_and_excess_quantity_are_not_recommended():
    p = product(pack="5 kg")
    r = Requirements(product="glucose",quantity="500 g")
    assert evaluate(p,r,IDENTITY)["classification"].startswith("Potential")
    p.availability = fact("Out of stock")
    assert evaluate(p,r,IDENTITY)["classification"] == "Non-compliant"


def test_impurity_quote_cannot_be_relabelled_as_purity():
    p = product()
    p.purity = Fact(value="99.8%",quote="Water content 99.8%")
    assert evaluate(p,Requirements(product="glucose",minimum_purity=99.5),IDENTITY)["checks"]["purity"] is None


def test_derivative_or_test_kit_is_not_the_requested_chemical():
    p = product()
    p.name = fact("Glucose oxidase test kit")
    assert evaluate(p,Requirements(product="glucose"),IDENTITY)["classification"] == "Non-compliant"


def test_pending_request_after_crash_is_not_replayed(tmp_path):
    import hashlib
    s = source(tmp_path,lambda request:pytest.fail("must not replay uncertain charge"))
    payload = {"query":"glucose"}
    key = hashlib.sha256(json.dumps(["2025-11-01","/web/search/live",payload],sort_keys=True,separators=(",",":")).encode()).hexdigest()
    with s.store.connect() as c:
        c.execute("INSERT INTO finder_cache VALUES(?,?,?,?,?,?,?,?,?)",(key,"/web/search/live","pending",None,0,"crashed",1,None,None))
    with pytest.raises(SourceUnavailable,match="interrupted"):
        s.post("/web/search/live",payload)
    assert s.store.usage()["reserved"] == 1


def test_material_before_quantity_and_multipack_wording():
    r = parse_requirements("Find analytical-grade glucose in 500 g packs with at least 99.5% purity")
    assert r.product == "glucose" and measure(r.pack_size) == (500,"g")
    r = parse_requirements("Find 2 x 500 g of analytical-grade glucose with minimum 99.5% purity")
    assert r.product == "glucose" and measure(r.quantity) == (1000,"g")
    assert measure(r.pack_size) == (500,"g")


def test_manually_supplied_marketplace_is_not_a_verified_seller():
    p = product("https://www.amazon.in/product/glucose")
    r = evaluate(p,Requirements(product="glucose"),IDENTITY)
    assert r["classification"].startswith("Potential") and not r["identity"]["verified"]


def test_negated_grade_and_typical_purity_do_not_pass():
    p = product()
    p.grade = Fact(value="AR",quote="AR grade is not available")
    p.purity = Fact(value="99.8%",quote="Typical purity 99.8%")
    r = evaluate(p,Requirements(product="glucose",grade="analytical",minimum_purity=99.5),IDENTITY)
    assert r["checks"]["grade"] is None and r["checks"]["purity"] is None
