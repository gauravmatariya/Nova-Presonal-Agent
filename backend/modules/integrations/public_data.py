"""Small read-only, source-linked queries. No credentials, files or conversation history."""
import json
import re
import threading
import time
from decimal import Decimal
from urllib.parse import quote

import requests

_lock = threading.Lock()
_last = {}
_package = r"(?:@[a-z0-9_~-]+/)?[a-z0-9][a-z0-9._~-]{0,100}"
_version = r"(?:(?:ka|ki|ke)\s+)?(?:latest\s+)?version(?:\s+(?:kya hai|batao|check karo|dikhao))?"
_topic = r"([\w \-+]{2,90})"
_patterns = {
    "package": rf"(pypi|npm)(?: par)?\s+({_package})\s+{_version}",
    "package_first": rf"(?:latest )?(pypi|npm) version (?:of |for )?({_package})",
    "github": r"github (?:repo )?([a-z0-9-]{1,39}/[a-z0-9_][a-z0-9_.-]{0,99})(?: stars| details| dikhao)?",
    "currency": r"(?:convert )?(\d{1,10}(?:\.\d{1,4})?) ([a-z]{3}) (?:to|in|se) ([a-z]{3})(?: mein| me)?",
    "worldbank": r"world bank (population|gdp) (?:of |for )?([a-z]{2,3}|india)",
    "papers": rf"(?:crossref|research papers|papers) (?:on |for |search |dhundo ){_topic}",
    "books": rf"(?:open library|books) (?:on |about |by |search |dhundo ){_topic}",
    "nasa": rf"nasa (?:images|photos) (?:of |for |search |dikhao ){_topic}",
}


def parse_lookup(message):
    text = " ".join(message.strip().rstrip("?!।.").split())
    if len(text) > 180 or re.search(r"\b(?:password|token|secret|api key|then|phir|karo aur|banao|install|delete)\b|sk-|[\w-]{40,}", text, re.I):
        return None
    for name, pattern in _patterns.items():
        match = re.fullmatch(pattern, text, re.I)
        if match:
            if name.startswith("package") and match[1].lower() == "pypi" and "/" in match[2]:
                return None
            return name, match.groups()
    return None


def _get(url, **params):
    host = url.split("/")[2]
    with _lock:
        now = time.monotonic()
        if host != "api.github.com" and now - _last.get(host, -10) < 1:
            raise ValueError("Please retry shortly")
        _last[host] = now
    with requests.get(url, params=params, timeout=(2, 4), stream=True, allow_redirects=False,
                      headers={"User-Agent": "NovaDesktop/1.0 (+https://nova-ai-blond-pi.vercel.app)"}) as response:
        if url.startswith("https://api.github.com/repos/") and response.status_code == 301:
            target = response.headers.get("Location", "")
            if re.fullmatch(r"https://api\.github\.com/repositories/\d+", target):
                return _get(target)
        if response.status_code != 200:
            raise ValueError("No public result")
        raw = bytearray()
        for chunk in response.iter_content(32768):
            raw.extend(chunk)
            if len(raw) > 4_000_000 or time.monotonic() - now > 8:
                raise ValueError("Response exceeds limits")
        return json.loads(raw)


def _source(title, url):
    return {"title": " ".join(str(title).split())[:145], "url": url}


def _query(name, args):
    if name.startswith("package"):
        registry, package = (v.lower() for v in args)
        if registry == "npm":
            item = _get("https://registry.npmjs.org/" + quote(package, safe="@") + "/latest")
            url = "https://www.npmjs.com/package/" + package
        else:
            item = _get(f"https://pypi.org/pypi/{package}/json")["info"]
            url = f"https://pypi.org/project/{package}/"
        return [_source(f"{registry} · {package} latest version {item['version']}", url)]
    if name == "github":
        repo = _get("https://api.github.com/repos/" + args[0])
        return [_source(f"{args[0]} · {repo['stargazers_count']} stars · {repo['language'] or 'GitHub'}",
                        "https://github.com/" + args[0])]
    if name == "currency":
        amount, base, target = (v.upper() for v in args)
        url = f"https://api.frankfurter.dev/v2/rate/{base}/{target}"
        data = _get(url)
        value = Decimal(amount) * Decimal(str(data["rate"]))
        return [_source(f"{amount} {base} ≈ {value:,.2f} {target} ({data['date']}, Frankfurter)", url)]
    if name == "worldbank":
        metric, country = (v.upper() for v in args)
        code = "NY.GDP.MKTP.CD" if metric == "GDP" else "SP.POP.TOTL"
        country = "IN" if country == "INDIA" else country
        row = _get(f"https://api.worldbank.org/v2/country/{country}/indicator/{code}", format="json", mrnev=1)[1][0]
        unit = " USD" if metric == "GDP" else ""
        return [_source(f"{row['country']['value']} {metric} ({row['date']}) · {row['value']:,.0f}{unit}",
                        f"https://data.worldbank.org/indicator/{code}?locations={country}")]
    if name == "papers":
        rows = _get("https://api.crossref.org/works", **{"query.title":args[0], "rows":3, "select":"DOI,title"})
        return [_source(x["title"][0], "https://doi.org/" + quote(x["DOI"])) for x in rows["message"]["items"]
                if x.get("title") and x.get("DOI")]
    if name == "books":
        rows = _get("https://openlibrary.org/search.json", q=args[0], limit=3, fields="key,title,author_name")
        return [_source(x["title"] + " · " + ", ".join(x.get("author_name", [])[:2]),
                        "https://openlibrary.org" + x["key"]) for x in rows["docs"]
                if re.fullmatch(r"/works/OL\d+W", x.get("key", ""))]
    if name == "nasa":
        rows = _get("https://images-api.nasa.gov/search", q=args[0], media_type="image", page_size=3)
        return [_source(item["title"], "https://images.nasa.gov/details/" + quote(item["nasa_id"], safe=""))
                for row in rows["collection"]["items"] for item in row["data"][:1]]
    return []


def lookup(message):
    request = parse_lookup(message)
    if request is None:
        return None
    try:
        sources = _query(*request)
    except (requests.RequestException, ValueError, TypeError, IndexError, KeyError, ArithmeticError):
        sources = []
    answer = "\n".join(s["title"] for s in sources) or "Public source se result verify nahi hua. Naam check karke phir try karo."
    return {"intent":"web_task", "action":"public_lookup", "target":message, "sources":sources,
            "speak":answer, "result":{"success":bool(sources), "message":answer, "sources":sources}}
