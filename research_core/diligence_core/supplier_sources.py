"""Capped Crustdata discovery, isolated from Accounts Payable databases.

Schemas checked against docs.crustdata.com (2025-11-01 API) on 2026-11-06.
Uncertain/failed POSTs are never automatically replayed. Cache and reservations
survive a restart; only a newly submitted search can consume additional budget.
"""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

import httpx

from .supplier_rules import now, safe_url, domain, canonical_url

BASE = "https://api.crustdata.com"
VERSION = "2025-11-01"
RUN_CAP = 15.0
TOTAL_CAP = 60.0  # Entire feature database, not per process or browser session.
LIMITS = {"/web/search/live": 3, "/web/enrich/live": 6, "/company/identify": 1, "/company/enrich": 3}


class SourceUnavailable(RuntimeError):
    pass


class SourceStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS finder_runs(id TEXT PRIMARY KEY, raw TEXT NOT NULL, state TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS finder_cache(key TEXT PRIMARY KEY, endpoint TEXT, status TEXT, response TEXT, at REAL,
                run_id TEXT, reserved REAL NOT NULL DEFAULT 0, actual REAL, error TEXT);
            CREATE TABLE IF NOT EXISTS finder_rate(endpoint TEXT PRIMARY KEY, next_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS finder_redirects(url TEXT PRIMARY KEY, resolved TEXT, at REAL);
            CREATE TABLE IF NOT EXISTS finder_account_cache(key TEXT PRIMARY KEY, response TEXT NOT NULL, at REAL NOT NULL);
            ''')

    def connect(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def save(self, rid, raw, state):
        with self.connect() as c:
            c.execute("INSERT INTO finder_runs VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,updated=excluded.updated",
                      (rid, raw, json.dumps(state), now()))

    def get(self, rid):
        with self.connect() as c:
            r = c.execute("SELECT * FROM finder_runs WHERE id=?", (rid,)).fetchone()
        if not r:
            raise KeyError(rid)
        return {"id": rid, "raw": r["raw"], "state": json.loads(r["state"]), "updated": r["updated"]}

    def recent(self):
        with self.connect() as c:
            return [dict(x) for x in c.execute("SELECT id,raw,updated FROM finder_runs WHERE json_extract(state,'$.schema_version')=1 ORDER BY updated DESC LIMIT 5")]

    def usage(self, rid=None):
        with self.connect() as c:
            rows = list(c.execute("SELECT endpoint,status,reserved,actual FROM finder_cache" + (" WHERE run_id=?" if rid else ""), (rid,) if rid else ()))
        return {"reserved": round(sum(max(r["reserved"], r["actual"] or 0) for r in rows), 3),
                "reported_credits": round(sum(r["actual"] or 0 for r in rows), 3),
                "unreported_calls": sum(r["actual"] is None and r["reserved"] > 0 for r in rows),
                "calls": len(rows), "endpoints": sorted(set(r["endpoint"] for r in rows))}


class CrustSources:
    def __init__(self, store, key, rid, *, transport=None, sleep=time.sleep):
        self.store, self.key, self.rid, self.sleep = store, key, rid, sleep
        self.client = httpx.Client(transport=transport, timeout=40, follow_redirects=False,
            headers={"Authorization": "Bearer " + key, "x-api-version": VERSION, "Content-Type": "application/json"})
        self.permissions, self.balance, self.cache_hits = {}, None, 0

    def close(self):
        self.client.close()

    def resolve_search_url(self, url):
        """Google sometimes wraps result URLs. Read only its redirect header.

        No API key, cookies, product fetch, or paid request is involved. Never
        follow the returned destination here; product content goes via Web Fetch.
        """
        from urllib.parse import urlparse, urljoin
        if domain(url) != "google.com" or urlparse(url).path not in ("/goto","/url"):
            return canonical_url(url) if safe_url(url) else ""
        with self.store.connect() as c:
            cached = c.execute("SELECT resolved FROM finder_redirects WHERE url=?",(url,)).fetchone()
        if cached:
            return cached[0] or ""
        result = ""
        try:
            # Deliberately do not use self.client: it contains the Crustdata key.
            response = httpx.get(url,timeout=8,follow_redirects=False)
            location = urljoin(url,response.headers.get("location", ""))
            if response.status_code in (301,302,303,307,308) and safe_url(location) and domain(location) != "google.com":
                result = canonical_url(location)
        except httpx.HTTPError:
            pass
        with self.store.connect() as c:
            c.execute("INSERT OR REPLACE INTO finder_redirects VALUES(?,?,?)",(url,result,time.time()))
        return result

    def preflight(self):
        if not self.key:
            raise SourceUnavailable("Live Crustdata is unavailable: no configured key, or offline mode is enabled. Existing research reviews still work.")
        # Free introspection. No top-up, billing or subscription APIs are called.
        balance = self._get("/account/credits")
        self.balance = float(balance.get("account", {}).get("credits", 0))
        if self.balance < RUN_CAP + 100:
            raise SourceUnavailable("Credit protection stopped this search: fewer than 115 existing credits remain. No top-up will be attempted.")
        for path in LIMITS:
            data = self._get("/account/endpoints", {"path": path})
            entry = next((e for e in data.get("endpoints", []) if e.get("path") == path), {})
            self.permissions[path] = entry
        if self.permissions.get("/web/enrich/live", {}).get("status") != "enabled":
            raise SourceUnavailable("Web Fetch is not enabled on this account. Product verification is unavailable; no paid searches were attempted.")

    def _get(self, path, params=None):
        cache_key = hashlib.sha256(json.dumps([self.key,path,params],sort_keys=True).encode()).hexdigest()
        if path == "/account/endpoints":
            with self.store.connect() as c:
                cached = c.execute("SELECT response,at FROM finder_account_cache WHERE key=?",(cache_key,)).fetchone()
            if cached and time.time() - cached["at"] < 600:
                return json.loads(cached["response"])
        try:
            r = self.client.get(BASE + path, params=params)
            if r.status_code != 200:
                raise SourceUnavailable(f"Free account check returned HTTP {r.status_code}; stopped before paid discovery.")
            data = r.json()
            with self.store.connect() as c:
                c.execute("INSERT OR REPLACE INTO finder_account_cache VALUES(?,?,?)",(cache_key,json.dumps(data),time.time()))
            return data
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceUnavailable("Account availability / credit balance could not be checked; paid discovery was not started.") from exc

    def post(self, path, payload):
        permission = self.permissions.get(path, {})
        if permission.get("status") != "enabled":
            raise SourceUnavailable(f"{path} is unavailable on this account; it will not be retried.")
        # Identify is documented as free; all other costs come from the account.
        base = permission.get("base_credits", 0 if path == "/company/identify" else None)
        if base is None:
            raise SourceUnavailable(f"No credit price was reported for {path}; refusing an unpriced request.")
        cost = float(base)
        if path == "/company/enrich":
            if payload.get("fields") != ["basic_info"] or len(payload.get("crustdata_company_ids", [])) != 1:
                raise SourceUnavailable("Only one basic company record can be enriched per budget reservation.")
            # Disabled fields must never be used as evidence.
            disabled = permission.get("fields", {}).get("disabled", [])
            if "basic_info" in disabled:
                raise SourceUnavailable("Basic company enrichment is disabled.")
        canonical = json.dumps([VERSION, path, payload], sort_keys=True, separators=(",", ":"))
        key = hashlib.sha256(canonical.encode()).hexdigest()
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            previous = c.execute("SELECT * FROM finder_cache WHERE key=?", (key,)).fetchone()
            if previous:
                if previous["status"] == "complete":
                    # Search/product facts must not silently outlive their evidence date.
                    if time.time() - previous["at"] > 86400:
                        raise SourceUnavailable("Cached source is over 24 hours old. Refresh requires an explicit budget review; no repeat charge was made.")
                    self.cache_hits += 1
                    return json.loads(previous["response"]), previous["at"]
                raise SourceUnavailable(previous["error"] or "A previous request was interrupted. Its charge is uncertain; it will not be repeated automatically.")
            total = c.execute("SELECT COALESCE(SUM(MAX(reserved,COALESCE(actual,0))),0) FROM finder_cache").fetchone()[0]
            used = c.execute("SELECT COALESCE(SUM(MAX(reserved,COALESCE(actual,0))),0) FROM finder_cache WHERE run_id=?", (self.rid,)).fetchone()[0]
            calls = c.execute("SELECT COUNT(*) FROM finder_cache WHERE run_id=? AND endpoint=?", (self.rid,path)).fetchone()[0]
            if total + cost > TOTAL_CAP or used + cost > RUN_CAP or calls >= LIMITS[path]:
                raise SourceUnavailable("The supplier-finder credit / request cap has been reached. Already collected evidence is retained.")
            # Persistent reservation BEFORE network I/O; a crash cannot erase the budget.
            c.execute("INSERT INTO finder_cache VALUES(?,?,?,?,?,?,?,?,?)", (key,path,"pending",None,time.time(),self.rid,cost,None,None))
            rpm = min(float(permission.get("effective_rate_limit_rpm") or 10), 10 if path.startswith("/web") else 15)
            row = c.execute("SELECT next_at FROM finder_rate WHERE endpoint=?", (path,)).fetchone()
            next_at = max(time.time(), row[0] if row else 0)
            c.execute("INSERT OR REPLACE INTO finder_rate VALUES(?,?)", (path,next_at + 60/max(1,rpm)))
        delay = max(0, next_at - time.time())
        if delay:
            self.sleep(delay)
        actual = None
        try:
            response = self.client.post(BASE + path, json=payload)
            header = response.headers.get("x-credits-used")
            if header is not None:
                actual = max(0, float(header))
            if response.status_code != 200:
                # Do not auto-retry timeouts, 429s or 5xx: charge may be uncertain.
                raise SourceUnavailable(f"{path} returned HTTP {response.status_code}; cached as failed, with no automatic retry.")
            data = response.json()
            if isinstance(data, dict) and data.get("success") is False:
                raise SourceUnavailable(f"{path} did not return usable results; no automatic retry.")
            with self.store.connect() as c:
                c.execute("UPDATE finder_cache SET status='complete',response=?,actual=?,at=? WHERE key=?", (json.dumps(data),actual,time.time(),key))
            if actual is not None and actual > cost:
                raise SourceUnavailable("Provider reported a charge above its advertised base price. Search stopped to protect credits; evidence is cached.")
            return data, time.time()
        except (httpx.HTTPError, ValueError, SourceUnavailable) as exc:
            message = str(exc) if isinstance(exc, SourceUnavailable) else "API response failed or timed out; charge is uncertain, so it will not be repeated automatically."
            with self.store.connect() as c:
                c.execute("UPDATE finder_cache SET status='failed',actual=?,error=? WHERE key=?", (actual,message,key))
            raise SourceUnavailable(message) from exc


def resolve_companies(data, hosts):
    """Company IDs collapse aliases; names alone never merge distinct suppliers."""
    result = {}
    entries = data if isinstance(data,list) else []
    for entry in entries:
        matches = entry.get("matches") or []
        ids = {m.get("company_data",{}).get("crustdata_company_id") for m in matches}
        ids.discard(None)
        if len(ids) != 1:
            continue
        company = matches[0].get("company_data", {})
        basic = company.get("basic_info") or {}
        domains = basic.get("all_domains") or []
        domains = [domains] if isinstance(domains,str) else list(domains)
        domains += [basic.get("primary_domain", ""), basic.get("website_domain", ""), basic.get("website", ""), basic.get("domain", "")]
        website_domains = {str(x).lower().replace("https://", "").replace("http://", "").removeprefix("www.").split("/")[0] for x in domains}
        matched = entry.get("matched_on")
        # An exact domain lookup is itself the identity source, never a legal/certification claim.
        if isinstance(matched, str):
            domains.append(matched)
        if isinstance(matched, dict):
            domains.extend(str(v) for v in matched.values() if isinstance(v,str))
        normalized = {str(x).lower().replace("https://", "").replace("http://", "").removeprefix("www.").split("/")[0] for x in domains}
        for host in hosts:
            if host in normalized:
                result[host] = {"company_id": next(iter(ids)), "name": basic.get("name") or basic.get("company_name") or host,
                    "verified": host in website_domains and float(matches[0].get("confidence_score",0)) >= 0.95, "source": BASE + "/company/identify", "retrieved_at": now(),
                    "note": "Exact domain matched a Crustdata company profile; this does not establish certification or authorised-distributor status.", "basic_info": basic}
    return result
