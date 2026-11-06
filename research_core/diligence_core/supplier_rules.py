"""Evidence-first material matching. No purchasing or messaging capabilities."""
import math
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel, Field


def now():
    return datetime.now(timezone.utc).isoformat()


class Requirements(BaseModel):
    product: str = ""
    grade: str | None = None
    minimum_purity: float | None = Field(default=None, ge=0, le=100)
    quantity: str | None = None
    pack_size: str | None = None
    destination: str | None = None
    delivery_days: int | None = Field(default=None, ge=0)
    require_in_stock: bool = False
    other_constraints: list[str] = Field(default_factory=list)


class Fact(BaseModel):
    value: str = ""
    quote: str = ""


class Product(BaseModel):
    url: str
    name: Fact = Field(default_factory=Fact)
    supplier: Fact = Field(default_factory=Fact)
    manufacturer: Fact = Field(default_factory=Fact)
    grade: Fact = Field(default_factory=Fact)
    purity: Fact = Field(default_factory=Fact)
    pack_size: Fact = Field(default_factory=Fact)
    price: Fact = Field(default_factory=Fact)
    delivery: Fact = Field(default_factory=Fact)
    supplier_role: Fact = Field(default_factory=Fact)
    availability: Fact = Field(default_factory=Fact)


class Products(BaseModel):
    products: list[Product] = Field(default_factory=list)


NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10, "fourteen": 14}
UNITS = r"(?:kilograms?|kg|grams?|gm|g|milligrams?|mg|millilit(?:er|re)s?|ml|lit(?:er|re)s?|l)"
MEASURE = rf"(\d+(?:\.\d+)?)\s*({UNITS})\b"
GRADES = {"analytical": r"\b(?:analytical[ -](?:grade|reagent)|AR|A\.R\.?)\b", "acs": r"\bACS\b", "hplc": r"\bHPLC\b", "lc-ms": r"\bLC[ -]?MS\b", "reagent": r"\breagent[ -]grade\b", "molecular biology": r"\bmolecular[ -]biology(?:[ -]grade)?\b"}


def grade_key(text):
    for key, pattern in GRADES.items():
        if re.search(pattern, text or "", re.I):
            return key
    return (text or "").strip().lower() or None


def parse_requirements(raw):
    """Fast no-key path; the shared model can refine this for other phrasing."""
    text = " ".join(raw.split())
    purity = re.search(r"(?:at least|min(?:imum)?\.?|>=|≥)\s*(\d+(?:\.\d+)?)\s*%", text, re.I)
    if not purity:
        purity = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:purity|pure)", text, re.I)
    if not purity:
        purity = re.search(r"(?:purity|assay)\s*[:=>≥]*\s*(\d+(?:\.\d+)?)\s*%",text,re.I)
    quantities = list(re.finditer(MEASURE, text, re.I))
    pack = re.search(rf"(?:packs?(?:\s+size)?(?:\s+of)?|bottles?\s+of)\s*[:=]?\s*({MEASURE})", text, re.I)
    if not pack:
        pack = re.search(rf"({MEASURE})\s*(?:packs?|bottles?)\b",text,re.I)
    multiple = re.search(rf"(\d+)\s*(?:x|packs? of|bottles? of)\s*({MEASURE})",text,re.I)
    dest = re.search(r"(?:delivery\s+to|deliver(?:ed)?\s+to|ship(?:ping|ped)?\s+to|destination\s*:)\s*(.+?)(?=\s+(?:within|in|by)\b|[.;]|$)", text, re.I)
    days = re.search(r"(?:within|in)\s+(\d+|" + "|".join(NUMBERS) + r")\s+days?", text, re.I)
    product = re.sub(r"^(?:please\s+)?(?:find|search(?:\s+for)?|source|buy|I need|we need|looking for)\s+", "", text, flags=re.I)
    product = re.sub(rf"^{MEASURE}\s*(?:of\s+)?", "", product, flags=re.I)
    for pattern in GRADES.values():
        product = re.sub(pattern, "", product, flags=re.I)
    product = re.split(r"\s+(?:with|having|available|for delivery|delivered|delivery|within|in packs|pack size|to IIT)\b|,", product, maxsplit=1, flags=re.I)[0]
    product = re.sub(rf"^\d+\s*(?:x|packs? of|bottles? of)\s*{MEASURE}\s*(?:of\s+)?", "",product,flags=re.I)
    product = re.split(rf"\s+(?:in\s+)?\d+(?:\.\d+)?\s*{UNITS}\b",product,maxsplit=1,flags=re.I)[0]
    product = re.sub(r"^[-\s]+|[-\s.]+$", "", product)
    other = []
    if re.search(r"\b(?:sterile|endotoxin|CAS|certified|anhydrous|monohydrate|dihydrate)\b", text, re.I):
        # Chemical form remains in product, but do not silently drop extra constraints.
        other = ["Check chemical form / additional specification against the original request"]
    if re.search(r"\b(?:by\s+\d|business days|working days)\b", text, re.I):
        other.append("An absolute date or business-day deadline needs confirmation")
    return Requirements(product=product[:200], grade=next((k for k,p in GRADES.items() if re.search(p,text,re.I)),None),
        minimum_purity=float(purity[1]) if purity else None,
        quantity=(f"{int(multiple[1])*float(multiple[3]):g} {multiple[4]}" if multiple else quantities[0][0] if quantities else None), pack_size=multiple[2] if multiple else pack[1] if pack else None,
        destination=dest[1].strip(" ,") if dest else None,
        delivery_days=(int(days[1]) if days[1].isdigit() else NUMBERS[days[1].lower()]) if days else None,
        require_in_stock=bool(re.search(r"\b(?:in stock|available)\b",text,re.I)),
        other_constraints=other)


def measure(text):
    m = re.search(MEASURE, text or "", re.I)
    if not m:
        return None
    value, unit = float(m[1]), m[2].lower()
    if unit in ("kg", "kilogram", "kilograms"):
        return value * 1000, "g"
    if unit in ("mg", "milligram", "milligrams"):
        return value / 1000, "g"
    if unit in ("g", "gm", "gram", "grams"):
        return value, "g"
    if unit in ("l", "liter", "liters", "litre", "litres"):
        return value * 1000, "ml"
    return value, "ml"


def purity_number(text):
    if re.search(r"at most|maximum|\bmax\b|typical|approximately|not guaranteed|[<≤]", text or "", re.I):
        return None
    interval = re.search(r"(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*%", text or "")
    values = re.findall(r"(\d+(?:\.\d+)?)\s*%", text or "")
    # A range's lower bound is conservative. Do not use impurity limits as purity.
    if not values or re.search(r"impurit|water content|moisture|loss on drying", text or "", re.I):
        return None
    return min([float(x) for x in values] + ([float(interval[1])] if interval else []))


def canonical_url(url):
    from urllib.parse import parse_qsl, urlencode, urlunparse
    p = urlparse(url)
    query = [(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith("utm_") and k.lower() not in ("srsltid","gclid","fbclid")]
    return urlunparse((p.scheme,p.netloc,p.path,p.params,urlencode(query),""))


def safe_url(url):
    import ipaddress
    try:
        p = urlparse(url)
        host = p.hostname or ""
        if p.scheme not in ("http", "https") or p.username or p.password or not host or "." not in host or host.endswith((".local", ".localhost", ".internal")):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return host not in ("localhost", "metadata.google.internal")
    except ValueError:
        return False


def domain(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.links, self.hidden = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.hidden += 1
        if tag == "a":
            self.links.append(dict(attrs).get("href", ""))

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(" ".join(data.split()))


def clean_page(content, url):
    p = PageParser()
    p.feed(content or "")
    text = "\n".join(p.parts) if p.parts else content or ""
    links = [urljoin(url, x) for x in p.links if re.search(r"(?:sds|msds|coa|certificate|datasheet|data-sheet|technical)", x, re.I)]
    return text[:50000], list(dict.fromkeys(x for x in links if safe_url(x)))[:8]


def norm(text):
    return " ".join(str(text).split()).casefold()


def validate_product(product, text):
    """Reject invented field values AND quotes, including model prompt injection."""
    for name in Product.model_fields:
        if name == "url":
            continue
        fact = getattr(product, name)
        if not fact.value or not fact.quote or norm(fact.quote) not in norm(text) or norm(fact.value) not in norm(fact.quote):
            setattr(product, name, Fact())
    return product


def fallback_product(url, title, text, req):
    p = Product(url=url)
    material_words = re.findall(r"[a-z0-9]+", req.product.lower())
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    named = [x for x in lines if len(x) < 350 and all(w in x.lower() for w in material_words)]
    if named:
        line = named[0]
        p.name = Fact(value=line, quote=line)
        # Read only this product's title/specification lines, not arbitrary percentages in a catalogue.
        if grade_key(line) in GRADES:
            p.grade = Fact(value=line, quote=line)
        if purity_number(line) is not None:
            p.purity = Fact(value=line, quote=line)
        if measure(line):
            p.pack_size = Fact(value=line, quote=line)
        if len(lines) <= 2:  # A single search listing, not an entire multi-product catalogue.
            for detail in lines:
                assay = re.search(r"(?:Assay|Purity)\s*[:=]?\s*(?:min\.?\s*)?[≥>]?[=]?\s*\d+(?:\.\d+)?\s*%",detail,re.I)
                if assay:
                    p.purity = Fact(value=assay[0],quote=assay[0])
                stock = re.search(r"out of stock|in stock|sold out|unavailable",detail,re.I)
                if stock:
                    p.availability = Fact(value=stock[0],quote=stock[0])
    # Conservative fallback: ambiguity stays missing; the model reader handles full specifications.
    return validate_product(p, text)


def evaluate(product, req, identity=None, retrieved_at=None, documents=None):
    checks, missing, failed, reasons = {}, [], [], []
    def check(key, condition, good, absent):
        checks[key] = condition
        if condition is True:
            reasons.append(good)
        elif condition is False:
            failed.append(absent)
        else:
            missing.append(absent)
    words = re.findall(r"[a-z0-9]+", req.product.lower())
    named = product.name.value.lower()
    incompatible_form = any(re.search(r"\b"+w+r"\b",product.name.quote,re.I) and not re.search(r"\b"+w+r"\b",req.product,re.I)
                            for w in ("kit","medium","oxidase","phosphate","dehydrogenase","solution"))
    material_match = all(re.search(r"\b"+re.escape(w)+r"\b",named) for w in words) and not incompatible_form
    check("material", (material_match if named and words else None), "Product name matches the requested material", "Product identity / chemical form needs confirmation")
    if req.grade:
        actual = grade_key(product.grade.value)
        if re.search(r"\b(?:not|no|unavailable)\b",product.grade.quote,re.I):
            actual = None
        check("grade", actual == grade_key(req.grade) if actual else None, "Requested grade is stated", "Requested grade is not established" if not actual else "Grade differs from the request")
    if req.minimum_purity is not None:
        purity = purity_number(product.purity.quote)
        check("purity", purity >= req.minimum_purity if purity is not None else None, f"Stated purity meets {req.minimum_purity:g}%", "Purity is missing" if purity is None else "Purity is below the requested minimum")
    pack, quantity, desired_pack = measure(product.pack_size.value), measure(req.quantity), measure(req.pack_size)
    count = None
    if req.pack_size:
        check("pack_size", pack == desired_pack if pack and desired_pack else None, "Requested pack size is listed", "Pack size differs or is not established")
    if req.quantity:
        sufficient = None if not pack or not quantity else pack[1] == quantity[1] and pack[0] > 0
        if sufficient:
            count = math.ceil(quantity[0] / pack[0])
            if not math.isclose(count * pack[0],quantity[0],rel_tol=1e-6):
                sufficient = None
        quantity_gap = "Listed packs require buying more than the requested quantity" if count and sufficient is None else "Compatible quantity / pack size is missing"
        check("quantity", sufficient, f"{count} pack(s) cover the requested quantity; stock not reserved", quantity_gap)
    availability = product.availability.value
    unavailable = bool(re.search(r"out of stock|unavailable|discontinued|not available|sold out",availability,re.I))
    if req.require_in_stock or unavailable:
        stock = False if unavailable else True if re.search(r"\bin stock\b|available now",availability,re.I) else None
        check("availability",stock,"Page explicitly lists the product in stock; stock not reserved","Product is listed unavailable" if unavailable else "Current stock is not established")
    identity = identity or {}
    marketplace = any(domain(product.url) == x or domain(product.url).endswith("."+x) for x in ("amazon.in","amazon.com","indiamart.com","tradeindia.com","jiomart.com","ubuy.co.in","alibaba.com","flipkart.com"))
    if marketplace:
        identity = dict(identity,verified=False,name=(identity.get("name") or domain(product.url)) + " (marketplace; seller unverified)")
    check("supplier_identity", True if identity.get("verified") else None, "Product host matches the resolved company website", "Supplier identity / official product host is not verified")
    delivery_text = product.delivery.value
    destination_match = req.destination and norm(req.destination) in norm(delivery_text)
    deadline = re.search(r"(?:deliver(?:y|ed))[^.;]{0,120}?(?:within|in|up to|maximum|max\.?)\s*(\d+)\s*(?:calendar\s+)?days?", delivery_text, re.I)
    is_business = bool(re.search(r"business|working", delivery_text, re.I))
    delivery_days = int(deadline[1]) if deadline and not is_business else None
    confirmed = bool(destination_match and re.search(r"guarantee|confirmed|will be delivered", delivery_text, re.I) and not re.search(r"estimate|subject to|not guaranteed|not confirmed|cannot|can't|no guarantee|not available|unconfirmed|dispatch|ships?\b", delivery_text, re.I))
    delivery_status = "confirmed" if confirmed else "estimated" if re.search(r"deliver(?:y|ed)",delivery_text,re.I) else "unknown"
    if req.destination:
        check("destination", True if confirmed else None, "Source explicitly confirms the requested destination", "Delivery to the destination is not confirmed")
    if req.delivery_days is not None:
        meets = delivery_days <= req.delivery_days if delivery_days is not None else None
        check("deadline", (meets if confirmed or meets is False else None), "Confirmed delivery meets the deadline", "Delivery exceeds the deadline" if meets is False else "Delivery within the deadline is unconfirmed")
    missing.extend(req.other_constraints)
    classification = "Non-compliant" if failed else "Potential match — evidence missing" if missing else "Verified match"
    return {"product": product.model_dump(), "supplier": identity.get("name") or product.supplier.value or domain(product.url),
        "identity": identity, "classification": classification, "checks": checks, "reasons": reasons,
        "missing": missing, "failures": failed, "pack_count": count, "delivery_status": delivery_status,
        "delivery_days": delivery_days, "retrieved_at": retrieved_at or now(), "documents": documents or []}


def rank_and_deduplicate(results):
    prices = {}
    for r in results:
        p = r["product"]
        price, pack = p["price"]["value"], measure(p["pack_size"]["value"])
        m = re.search(r"(INR|Rs\.?|₹|USD|\$|GBP|£|EUR|€)\s*([\d,]+(?:\.\d+)?)",price,re.I)
        if m and pack and pack[0] > 0:
            currency = {"rs":"INR","rs.":"INR","₹":"INR","$":"USD","£":"GBP","€":"EUR"}.get(m[1].lower(),m[1].upper())
            prices[p["url"]] = (currency,pack[1],float(m[2].replace(",",""))/pack[0])
    comparable = len({p[:2] for p in prices.values()}) == 1
    def score(r):
        p = r["product"]
        # Price only breaks ties in one currency/size basis; no cross-currency comparisons.
        return (r["classification"] == "Verified match", r["classification"] != "Non-compliant",
                sum(v is True for k,v in r["checks"].items() if k not in ("supplier_identity","destination","deadline")),
                bool(r["identity"].get("verified")), {"confirmed":2,"estimated":1,"unknown":0}[r["delivery_status"]],
                sum(bool(v.get("quote")) for v in p.values() if isinstance(v,dict)),
                -prices[p["url"]][2] if comparable and p["url"] in prices else float("-inf"))
    ranked = sorted(results, key=score, reverse=True)
    unique = {}
    for result in ranked:
        key = str(result["identity"].get("company_id") or domain(result["product"]["url"]))
        unique.setdefault(key, result)
    return list(unique.values())[:5]
