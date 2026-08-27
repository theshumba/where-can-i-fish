#!/usr/bin/env python3
"""
Harvest UK fishing waters from OpenStreetMap into data/waters.json.

Plain stdlib only, no pip installs. Every field is derived from an OSM tag or
from an ONS reverse lookup. Nothing here is invented: where a tag is absent the
record says "Not recorded" and the access state says "unknown".

Sources
  OpenStreetMap via Overpass, ODbL, attribution required.
  postcodes.io bulk reverse geocode, ONS data, Open Government Licence v3.
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
CACHE = ROOT / ".cache"

# Order matters. On 27 Aug 2026 the three canonical mirrors were all down
# (connection refused, 500, 502), so a working public mirror leads. They stay
# in the list because they are the canonical ones and will come back.
# overpass.osm.ch is deliberately absent: it serves Switzerland only and
# answers a GB query with zero elements, which reads as success.
OVERPASS_MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

QUERY = """[out:json][timeout:280];
area["ISO3166-1"="GB"][admin_level=2]->.gb;
(
  nwr["leisure"="fishing"](area.gb);
  nwr["sport"="fishing"](area.gb);
  nwr["fishing"="yes"](area.gb);
);
out center tags;
"""

UA = "where-can-i-fish/1.0 (UK fishing water register; build script)"

STAMPS = {
    "free": "Free fishing",
    "ticket": "Ticket",
    "club": "Club water",
    "syndicate": "Syndicate",
    "private": "No access",
    "unknown": "Not recorded",
}

# Plain English for the exact tag value, so the card stamp stays a bucket
# and the detail sheet stays precise.
ACCESS_NOTES = {
    "fishing=yes": "Fishing is allowed here",
    "fishing=permissive": "Allowed by the landowner, not a right of way",
    "fishing=members_only": "Members only",
    "fishing=member": "Members only",
    "fishing=customers": "Customers of the venue only",
    "fishing=fee": "A fee is charged",
    "fishing=permit": "A permit is required",
    "fishing=private": "Private, no angling",
    "fishing=no": "No angling here",
    "access=permit": "A permit is required",
    "access=customers": "Customers only",
    "access=permissive": "Allowed by the landowner, not a right of way",
    "access=private": "Private, no public access",
    "access=no": "No public access",
    "access=yes": "Open to the public",
    "access=members": "Members only",
    "fee=yes": "A fee is charged",
    "fee=no": "No fee charged",
    "club": "Recorded as a fishing club",
    "operator": "Run by an angling club or association",
    "syndicate": "Syndicate water, closed list",
    "": "Access not recorded",
}


def log(msg):
    print(msg, flush=True)


def http(url, data=None, headers=None, timeout=300):
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("User-Agent", UA)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_overpass():
    """Try each mirror twice. Take the first body that carries "elements"."""
    CACHE.mkdir(exist_ok=True)
    raw_cache = CACHE / "overpass.json"
    if "--cached" in sys.argv and raw_cache.exists():
        log("  using the cached Overpass answer, drop --cached for a fresh one")
        return json.loads(raw_cache.read_text(encoding="utf-8"))

    payload = QUERY.encode("utf-8")
    for attempt in (1, 2):
        for url in OVERPASS_MIRRORS:
            try:
                log("  Overpass attempt %d, %s" % (attempt, url))
                body = http(url, data=payload,
                            headers={"Content-Type": "text/plain; charset=utf-8"})
                if '"elements"' in body:
                    data = json.loads(body)
                    n = len(data.get("elements", []))
                    if n == 0:
                        log("  mirror answered with zero elements, not a UK database, moving on")
                        continue
                    log("  got %d bytes, %d elements, from %s" % (len(body), n, url))
                    raw_cache.write_text(body, encoding="utf-8")
                    return data
                log("  no elements in body, moving on")
            except Exception as e:
                log("  failed: %s" % e)
            time.sleep(2)
    raise SystemExit(
        "HARD STOP. All three Overpass mirrors failed twice. "
        "Not working around this with invented data."
    )


# ---------- tag mapping ----------

def pick(tags, *keys):
    for k in keys:
        v = (tags.get(k) or "").strip()
        if v and v.lower() not in ("no", "unknown", "none", "-"):
            return v
    return ""


NAME_KIND = [
    ("Reservoir",  r"\breservoirs?\b"),
    ("Canal",      r"\bcanal\b|\bnavigation\b"),
    ("River",      r"\briver\b|\bbrook\b|\bbeck\b|\bburn\b|\bstream\b|\bwater of\b|\bafon\b"),
    ("Stillwater", r"\blakes?\b|\bponds?\b|\bpools?\b|\bpits?\b|\bmere\b|\btarn\b"
                   r"|\bloch\b|\bllyn\b|\blough\b|\bbroad\b|\blagoon\b|\breservoirs?\b"),
    # bank furniture, not a water. Saying so beats calling a peg a lake.
    ("Fishing platform", r"\bplatforms?\b|\bpegs?\b|\bswims?\b|\bjetty\b|\bhide\b"),
    ("Fishery", r"\bfisher(y|ies)\b"),
]


def first_val(v):
    """OSM packs alternatives with semicolons, take the first."""
    return (v or "").split(";")[0].strip().lower()


def derive_kind(tags, name):
    water = first_val(tags.get("water"))
    natural = first_val(tags.get("natural"))
    waterway = first_val(tags.get("waterway"))
    landuse = first_val(tags.get("landuse"))

    if water in ("reservoir", "basin") or landuse == "reservoir":
        return "Reservoir"
    if water == "canal" or waterway == "canal":
        return "Canal"
    if water in ("river", "stream") or waterway in ("river", "stream", "riverbank"):
        return "River"
    if water in ("lake", "pond", "lagoon", "oxbow", "moat", "fishpond", "fish_pond") \
            or landuse == "aquaculture" or natural == "water":
        return "Stillwater"

    # nothing geographic tagged, read the name it was given
    for kind, pattern in NAME_KIND:
        if re.search(pattern, name.lower()):
            return kind

    # "Water" is the honest answer, and it is not treated as a river or a
    # stillwater anywhere downstream. The close season answer says so.
    return "Water"


def derive_access(tags, name):
    """Six states. unknown is the honest default and the commonest answer.

    Returns (state, plain english note). The fishing=* tag is preferred over
    access=* because it speaks about angling specifically, where access=* is
    about getting onto the land.
    """
    fishing = first_val(tags.get("fishing"))
    access = first_val(tags.get("access"))
    fee = first_val(tags.get("fee"))
    optype = first_val(tags.get("operator:type"))
    club = first_val(tags.get("club"))
    operator = tags.get("operator") or ""

    def note(key):
        return ACCESS_NOTES.get(key, ACCESS_NOTES[""])

    # a syndicate names itself, in the operator tag or the water's own name
    blob = (name + " " + operator).lower()
    if "syndicate" in blob:
        return "syndicate", note("syndicate")

    if fishing:
        key = "fishing=" + fishing
        if fishing in ("private", "no"):
            return "private", note(key)
        if fishing in ("members_only", "member", "members"):
            return "club", note(key)
        if fishing in ("customers", "fee", "permit", "ticket"):
            return "ticket", note(key)
        if fishing in ("yes", "permissive", "designated", "public"):
            return "free", note(key)

    if access:
        key = "access=" + access
        if access in ("private", "no"):
            return "private", note(key)
        if access in ("members", "membership"):
            return "club", note(key)
        if access in ("permit", "customers", "ticket"):
            return "ticket", note(key)
        if access in ("yes", "public", "permissive", "designated"):
            return "free", note(key)

    if fee == "yes":
        return "ticket", note("fee=yes")
    if optype in ("club", "association") or club in ("fishing", "sport", "yes"):
        return "club", note("club")
    if fee == "no":
        return "free", note("fee=no")

    # a feature the map calls an angling club is club water
    if re.search(r"angling (club|association|society)|fishing (club|association|society)", blob):
        return "club", note("operator")

    return "unknown", note("")


def derive_price(tags):
    fee = (tags.get("fee") or "").lower()
    charge = pick(tags, "charge", "fee:amount", "price")
    if charge:
        return charge
    if fee == "no":
        return "Free"
    return "Not recorded"


def derive_species(tags):
    v = pick(tags, "fish", "species", "species:en", "fish:species", "animal")
    if not v:
        return "Not recorded"
    # OSM packs multiple values with semicolons
    parts = [p.strip().replace("_", " ") for p in re.split(r"[;,]", v) if p.strip()]
    parts = [p[:1].upper() + p[1:] for p in parts]
    return ", ".join(parts)


def derive_where(tags):
    town = pick(tags, "addr:city", "addr:town", "addr:village", "addr:suburb")
    county = pick(tags, "addr:county", "addr:state")
    if town and county:
        return "%s, %s" % (town, county)
    return town or county or ""


def coord(el):
    if "lat" in el and "lon" in el:
        return el["lat"], el["lon"]
    c = el.get("center") or {}
    if "lat" in c and "lon" in c:
        return c["lat"], c["lon"]
    return None, None


def build_records(raw):
    out = []
    dropped_noname = 0
    dropped_nocoord = 0
    for el in raw.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name:
            dropped_noname += 1
            continue
        lat, lon = coord(el)
        if lat is None:
            dropped_nocoord += 1
            continue

        access, access_note = derive_access(tags, name)
        rec = {
            "id": "%s/%s" % (el.get("type"), el.get("id")),
            "name": name,
            "kind": derive_kind(tags, name),
            "where": derive_where(tags),
            "access": access,
            "accessNote": access_note,
            "stamp": STAMPS[access],
            "who": pick(tags, "operator", "operator:fishing", "owner") or "Not recorded",
            "price": derive_price(tags),
            "species": derive_species(tags),
            "lat": round(float(lat), 6),
            "lon": round(float(lon), 6),
            "osm": "%s/%s" % (el.get("type"), el.get("id")),
        }
        site = pick(tags, "website", "contact:website", "url")
        if site:
            if not site.startswith("http"):
                site = "https://" + site
            rec["website"] = site
        phone = pick(tags, "phone", "contact:phone", "contact:mobile")
        if phone:
            rec["phone"] = phone
        email = pick(tags, "email", "contact:email")
        if email:
            rec["email"] = email
        hours = pick(tags, "opening_hours")
        if hours:
            rec["hours"] = hours
        out.append(rec)

    log("  dropped %d unnamed, %d without a coordinate" % (dropped_noname, dropped_nocoord))
    out.sort(key=lambda r: r["name"].lower())
    return out


# ---------- dedupe ----------

def km_between(a, b):
    import math
    R, t = 6371.0, math.pi / 180
    dla = (b["lat"] - a["lat"]) * t
    dlo = (b["lon"] - a["lon"]) * t
    h = (math.sin(dla / 2) ** 2 +
         math.cos(a["lat"] * t) * math.cos(b["lat"] * t) * math.sin(dlo / 2) ** 2)
    return 2 * R * math.asin(min(1.0, math.sqrt(h)))


def richness(r):
    """How much this record actually says. Ways and relations win ties because
    they carry real geometry where a node is a single dropped pin."""
    score = sum(1 for k in ("who", "price", "species") if r[k] != "Not recorded")
    score += sum(1 for k in ("website", "phone", "email", "hours") if r.get(k))
    if r["access"] != "unknown":
        score += 2
    if r["where"]:
        score += 1
    if r["kind"] != "Water":
        score += 1
    if r["osm"].startswith(("way/", "relation/")):
        score += 0.5
    return score


def dedupe(records):
    """One OSM venue is often mapped several times: a node for the address and
    a way per lake. Same name within a kilometre is the same place to an angler,
    so keep the record that says the most and drop the rest."""
    groups = {}
    for r in records:
        key = re.sub(r"[^a-z0-9]", "", r["name"].lower())
        groups.setdefault(key, []).append(r)

    kept, dropped = [], 0
    for group in groups.values():
        clusters = []
        for r in group:
            for c in clusters:
                if km_between(c[0], r) < 1.0:
                    c.append(r)
                    break
            else:
                clusters.append([r])
        for c in clusters:
            c.sort(key=richness, reverse=True)
            kept.append(c[0])
            dropped += len(c) - 1

    log("  dropped %d duplicates, same name within a kilometre" % dropped)
    kept.sort(key=lambda r: r["name"].lower())
    return kept


# ---------- ONS reverse lookup, fills the blank "where" ----------

def fill_where(records):
    """Bulk reverse geocode through postcodes.io, 100 points per request."""
    CACHE.mkdir(exist_ok=True)
    cache_file = CACHE / "places.json"
    cache = {}
    if cache_file.exists():
        cache = json.loads(cache_file.read_text(encoding="utf-8"))

    def key(r):
        return "%.4f,%.4f" % (r["lat"], r["lon"])

    hit = 0
    for r in records:
        if not r["where"] and key(r) in cache:
            r["where"] = cache[key(r)]
            hit += 1
    if hit:
        log("  %d place names came from the local cache" % hit)

    todo = [r for r in records if not r["where"]]
    log("  %d records need a place name" % len(todo))
    filled = 0
    for i in range(0, len(todo), 100):
        batch = todo[i:i + 100]
        body = json.dumps({
            "geolocations": [
                {"longitude": r["lon"], "latitude": r["lat"], "radius": 20000, "limit": 1}
                for r in batch
            ]
        }).encode("utf-8")
        try:
            res = json.loads(http("https://api.postcodes.io/postcodes", data=body,
                                  headers={"Content-Type": "application/json"}, timeout=60))
        except Exception as e:
            log("  reverse batch %d failed: %s" % (i // 100, e))
            time.sleep(2)
            continue
        for rec, item in zip(batch, res.get("result") or []):
            hits = (item or {}).get("result") or []
            if not hits:
                continue
            h = hits[0]
            district = h.get("admin_district") or ""
            county = h.get("admin_county") or h.get("region") or ""
            if district and county and district != county:
                rec["where"] = "%s, %s" % (district, county)
            elif district or county:
                rec["where"] = district or county
            if rec["where"]:
                cache[key(rec)] = rec["where"]
                filled += 1
        log("  reverse geocoded %d / %d" % (min(i + 100, len(todo)), len(todo)))
        time.sleep(0.4)
    cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    log("  filled %d place names from ONS data" % filled)


# ---------- main ----------

def main():
    log("Phase 1, harvest")
    raw = fetch_overpass()
    log("  %d raw elements" % len(raw.get("elements", [])))

    records = build_records(raw)
    log("  %d named waters with a coordinate" % len(records))

    if len(records) < 400:
        log("  WARNING: fewer than 400 named waters. Check the tag mapping before shipping.")

    records = dedupe(records)
    log("  %d waters after dedupe" % len(records))

    fill_where(records)

    DATA.mkdir(exist_ok=True)
    (DATA / "waters.json").write_text(
        json.dumps(records, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    breakdown = {}
    kinds = {}
    for r in records:
        breakdown[r["access"]] = breakdown.get(r["access"], 0) + 1
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1

    meta = {
        "count": len(records),
        "harvested": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "breakdown": breakdown,
        "kinds": kinds,
        "withPrice": sum(1 for r in records if r["price"] != "Not recorded"),
        "withSpecies": sum(1 for r in records if r["species"] != "Not recorded"),
        "withOperator": sum(1 for r in records if r["who"] != "Not recorded"),
        "withWebsite": sum(1 for r in records if r.get("website")),
        "withPhone": sum(1 for r in records if r.get("phone")),
        "licences": {
            "waters": "Water data © OpenStreetMap contributors, ODbL.",
            "levels": "River levels from the Environment Agency real-time data API (Beta), Open Government Licence v3.",
            "places": "Place and postcode lookup from postcodes.io, ONS data, Open Government Licence v3.",
        },
    }
    (DATA / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log("")
    log("Wrote data/waters.json, %d waters" % len(records))
    for k in ("free", "ticket", "club", "syndicate", "private", "unknown"):
        log("  %-10s %d" % (k, breakdown.get(k, 0)))
    log("  price recorded    %d" % meta["withPrice"])
    log("  species recorded  %d" % meta["withSpecies"])
    log("  operator recorded %d" % meta["withOperator"])
    log("  website recorded  %d" % meta["withWebsite"])
    log("  phone recorded    %d" % meta["withPhone"])
    log("  kinds             %s" % kinds)


if __name__ == "__main__":
    main()
