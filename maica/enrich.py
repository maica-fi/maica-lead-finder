"""V2: hitta webbplats, plocka offentliga kontaktuppgifter och text.

Principer: PRH:s egen webbadress först, sök först när den saknas. Följ robots.txt.
Bara generiska funktionsadresser (info@, myynti@ ...) hamnar i huvudkolumnen;
personliga adresser (fornamn.efternamn@) sparas separat och ska inte användas utan laglig grund.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

UA = "MaicaLeadFinder/0.2 (+https://maica.fi)"
TIMEOUT = 10
MAX_BYTES = 1_500_000

# Kataloger, sociala medier m.m. som aldrig är bolagets egen sida
SKIP_DOMAINS = {
    "finder.fi", "fonecta.fi", "kauppalehti.fi", "asiakastieto.fi", "linkedin.com", "facebook.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "wikipedia.org", "ytj.fi", "prh.fi",
    "yritystele.fi", "inforegister.fi", "pagesjaunes.fr", "tiktok.com", "kompass.com", "yrityshaku.fi",
    "suomenyritykset.fi", "vainu.io", "nordisktelefonkatalog.fi", "01010.fi", "cylex.fi", "yelp.com",
    "tripadvisor.com", "google.com", "bing.com", "duckduckgo.com", "creditsafe.com", "ratsit.se",
    "proff.fi", "oikotie.fi", "indeed.com", "glassdoor.com", "mol.fi", "tyomarkkinatori.fi",
    "profinder.fi", "business.fi", "yritykset.fi", "opencorporates.com", "zoominfo.com", "rocketreach.co",
    "crunchbase.com", "lusha.com", "hotfrog.fi", "dnb.com", "bisnode.fi", "vainu.com", "northdata.com",
    "europages.com", "europages.fi", "talouselama.fi", "tilannehuone.fi", "reddit.com", "medium.com",
    "pinterest.com", "kauppalehti.fi", "nordicapis.com", "yritystiedot.fi", "firmaliste.fi",
    "kontakto.fi", "taloustutka.fi", "16100.fi", "finnfirma.fi", "yritysopas.fi", "tilinpaatos.fi",
    "suomi.fi", "vero.fi", "patentti.fi", "ytunnus.fi", "ytj.fi", "kaupparekisteri.fi",
    "yritys.wiki", "woorati.com", "yritykset.net", "firmenwissen.com", "dun.com", "owler.com",
}
_DIR_HINT = re.compile(r"profinder|finder\.|fonecta|asiakastieto|katalog|directory|yellowpages|kompass|zoominfo|\.wiki$", re.I)
GENERIC_LOCAL = {
    "info", "myynti", "sales", "asiakaspalvelu", "hello", "hei", "contact", "yhteys", "toimisto",
    "support", "palvelu", "office", "posti", "kontakt", "order", "tilaukset", "tilaus", "mail",
    "customerservice", "kundtjanst", "booking", "varaukset", "ajanvaraus", "laskutus", "billing",
}
JUNK_EMAIL = re.compile(r"(\.(png|jpe?g|gif|svg|webp)$|sentry|wixpress|example\.|domain\.com|email\.com|yourname|@2x)", re.I)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\d-])(?:\+358|0)[\s-]?\(?\d{1,3}\)?(?:[\s-]?\d){5,9}(?!\d)")
YTUNNUS_RE = re.compile(r"\d{7}-\d")
CONTACT_HINT = re.compile(r"yhteys|yhteystiedot|ota-yhteytta|kontakt|contact", re.I)
_LEGAL_FORMS = re.compile(r"\b(oy|oyj|ab|ky|tmi|ltd|inc)\b", re.I)


# ---------------------------------------------------------------- hjälpare
def _host(url: str) -> str:
    h = urlparse(url if "//" in url else "//" + url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def _skip(url: str) -> bool:
    h = _host(url)
    return bool(_DIR_HINT.search(h)) or any(h == d or h.endswith("." + d) for d in SKIP_DOMAINS)


def _norm(s: str) -> str:
    s = _LEGAL_FORMS.sub(" ", s.lower())
    return re.sub(r"[^a-z0-9äöå]", "", s.replace("ä", "a").replace("ö", "o").replace("å", "a"))


def name_matches_host(name: str, url: str) -> bool:
    """True om bolagsnamnet (utan Oy) rimligt återfinns i domänen."""
    host = _norm(_host(url).rsplit(".", 1)[0])
    full = _norm(name)
    if full and (full in host or host in full and len(host) >= 5):
        return True
    first = next((_norm(t) for t in _LEGAL_FORMS.sub(" ", name).split() if len(_norm(t)) >= 5), "")
    return bool(first) and first in host


def fetch(url: str, session: requests.Session | None = None) -> tuple[int, str]:
    s = session or requests
    try:
        r = s.get(url, headers={"User-Agent": UA, "Accept-Language": "fi,sv;q=0.8,en;q=0.5"},
                  timeout=TIMEOUT, stream=True, allow_redirects=True)
        ctype = r.headers.get("Content-Type", "")
        if "html" not in ctype and "text" not in ctype:
            return r.status_code, ""
        raw = r.raw.read(MAX_BYTES, decode_content=True)
        enc = r.encoding or "utf-8"
        return r.status_code, raw.decode(enc, errors="replace")
    except Exception:
        return 0, ""


_robots_cache: dict[str, robotparser.RobotFileParser | None] = {}


def robots_ok(url: str) -> bool:
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots_cache:
        rp = robotparser.RobotFileParser()
        status, text = fetch(base + "/robots.txt")
        if status == 200 and text:
            rp.parse(text.splitlines())
            _robots_cache[base] = rp
        else:
            _robots_cache[base] = None  # ingen robots.txt = tillåtet
    rp = _robots_cache[base]
    return True if rp is None else rp.can_fetch(UA, url)


# ---------------------------------------------------------------- webbplatssökning
class SearchAuthError(RuntimeError):
    """Ogiltig API-nyckel eller slut på kvot – ingen idé att försöka igen."""


class SerperSearch:
    """Serper.dev (Google-sökning via API). Samma gränssnitt som DDGS().text()."""
    URL = "https://google.serper.dev/search"

    def __init__(self, api_key: str):
        self.key = api_key

    def text(self, query: str, region: str | None = None, max_results: int = 10) -> list[dict]:
        r = requests.post(self.URL, headers={"X-API-KEY": self.key, "Content-Type": "application/json"},
                          json={"q": query, "gl": "fi", "hl": "fi", "num": max_results}, timeout=20)
        if r.status_code in (401, 403):
            raise SearchAuthError("Serper avvisade nyckeln (401/403) – kontrollera SERPER_API_KEY i Secrets.")
        if r.status_code == 429:
            raise SearchAuthError("Serper: kvoten är slut eller för många anrop (429).")
        r.raise_for_status()
        return [{"href": o.get("link", "")} for o in r.json().get("organic", [])]


def find_website(name: str, city: str, ddgs=None) -> tuple[str, str, str]:
    """Returnerar (url, säkerhet, tillstånd).
    säkerhet: 'high' | 'low' | ''.  tillstånd: 'ok' (sökte, fick svar) | 'none' (sökte, inget kandidatvärt) | 'error' (sökningen misslyckades)."""
    if ddgs is None:
        try:
            from ddgs import DDGS
        except ImportError:  # äldre paketnamn
            from duckduckgo_search import DDGS
        ddgs = DDGS()
    results = None
    for attempt in range(3):
        try:
            results = ddgs.text(f"{name} {city}", region="fi-fi", max_results=10)
            break
        except SearchAuthError:
            raise
        except Exception:
            time.sleep(5 * (attempt + 1))
    if results is None:
        return "", "", "error"
    cands = [r.get("href", "") for r in results if r.get("href") and not _skip(r["href"])]
    for u in cands:
        if name_matches_host(name, u):
            return f"{urlparse(u).scheme}://{urlparse(u).netloc}/", "high", "ok"
    if cands:
        return f"{urlparse(cands[0]).scheme}://{urlparse(cands[0]).netloc}/", "low", "ok"
    return "", "", "none"


# ---------------------------------------------------------------- skrapning
def is_mobile(ph: str) -> bool:
    d = re.sub(r"\D", "", ph)
    return d.startswith(("3584", "3585", "04", "05"))


def _clean_phone(p: str) -> str:
    p = re.sub(r"[^\d+]", "", p)
    d = re.sub(r"\D", "", p)
    if d.startswith(("0600", "0700", "358600", "358700")):  # betalnummer
        return ""
    return p if 8 <= len(d) <= 13 else ""


def extract_contacts(html: str) -> tuple[set[str], set[str]]:
    soup = BeautifulSoup(html, "html.parser")
    emails, phones = set(), set()
    for a in soup.select("a[href^='mailto:']"):
        emails.add(a["href"][7:].split("?")[0].strip().lower())
    for a in soup.select("a[href^='tel:']"):
        ph = _clean_phone(a["href"][4:])
        if ph:
            phones.add(ph)
    text = soup.get_text(" ", strip=True)
    emails.update(e.lower() for e in EMAIL_RE.findall(text))
    scrub = YTUNNUS_RE.sub(" ", text)  # Y-tunnus ska inte tolkas som telefon
    for m in PHONE_RE.findall(scrub):
        ph = _clean_phone(m)
        if ph:
            phones.add(ph)
    emails = {e for e in emails if e and not JUNK_EMAIL.search(e)}
    return emails, phones


def page_text(html: str, limit: int = 1500) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        t.decompose()
    parts = [soup.title.get_text(" ", strip=True) if soup.title else ""]
    md = soup.find("meta", attrs={"name": "description"})
    if md and md.get("content"):
        parts.append(md["content"].strip())
    parts += [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2"])[:6]]
    parts.append(soup.get_text(" ", strip=True))
    return re.sub(r"\s+", " ", " | ".join(p for p in parts if p))[:limit]


def verify_company(name: str, business_id: str, text: str) -> bool:
    """Är webbplatsen verkligen bolagets? Kräver Y-tunnus eller alla namnord i sidtexten."""
    t = text.lower()
    if business_id and (business_id in text or business_id.replace("-", "") in text):
        return True
    tokens = [w for w in re.findall(r"[a-zåäö0-9]+", _LEGAL_FORMS.sub(" ", name.lower())) if len(w) >= 3]
    return bool(tokens) and all(w in t for w in tokens)


def _split_emails(emails: set[str], site_host: str) -> tuple[list[str], list[str]]:
    generic, personal = [], []
    base = ".".join(site_host.split(".")[-2:])
    for e in sorted(emails):
        local, _, dom = e.partition("@")
        (generic if local in GENERIC_LOCAL else personal).append(e)
    # generiska på egen domän först
    generic.sort(key=lambda e: not e.endswith("@" + base) and not e.endswith("." + base))
    return generic, personal


def scrape_site(url: str, pause: float = 0.5) -> dict:
    out = {"emails_generic": [], "emails_personal": [], "phones": [], "phones_mobile": [], "about_text": "",
           "pages_visited": [], "scrape_status": "ok", "_text": ""}
    if not robots_ok(url):
        out["scrape_status"] = "blockerad av robots.txt"
        return out
    status, html = fetch(url)
    if status != 200 or not html:
        out["scrape_status"] = f"kunde inte hämtas ({status})"
        return out
    out["pages_visited"].append(url)
    out["about_text"] = page_text(html)
    out["_text"] = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    emails, phones = extract_contacts(html)

    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        full = urljoin(url, a["href"])
        if _host(full) == _host(url) and CONTACT_HINT.search(a["href"] + " " + a.get_text()) and full not in links and full != url:
            links.append(full)
    for link in links[:2]:
        if not robots_ok(link):
            continue
        time.sleep(pause)
        st, h2 = fetch(link)
        if st == 200 and h2:
            out["pages_visited"].append(link)
            out["_text"] += " " + BeautifulSoup(h2, "html.parser").get_text(" ", strip=True)
            e2, p2 = extract_contacts(h2)
            emails |= e2
            phones |= p2
    out["emails_generic"], out["emails_personal"] = _split_emails(emails, _host(url))
    out["phones"] = [p for p in sorted(phones) if not is_mobile(p)][:5]
    out["phones_mobile"] = [p for p in sorted(phones) if is_mobile(p)][:5]  # ofta personalens egna nummer
    return out


# ---------------------------------------------------------------- huvudfunktion
def enrich_df(df, max_n: int = 30, use_search: bool = True, workers: int = 6, search_pause: float | None = None, searcher=None):
    """Berikar de max_n första raderna. Returnerar ny DataFrame med extra kolumner."""
    import pandas as pd

    df = df.copy().reset_index(drop=True)
    cols = ["website_final", "website_candidate", "website_source", "website_confidence", "email_generic", "email_personal",
            "phone", "phone_mobile", "about_text", "pages_visited", "scrape_status"]
    for c in cols:
        df[c] = ""
    n = min(max_n, len(df))

    ddgs = searcher
    if use_search and ddgs is None:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        ddgs = DDGS()
    if search_pause is None:
        search_pause = 0.3 if searcher is not None else 3.0
    consecutive_errors = 0

    targets: dict[int, str] = {}
    for i in range(n):
        row = df.loc[i]
        url, src, conf, state = (row["website"] or "").strip(), "", "", ""
        if url:
            src, conf = "PRH", "high"
        elif use_search and row["name"]:
            if consecutive_errors >= 5:
                state = "error"  # sökmotorn svarar inte – sluta försöka, spara tid
            else:
                url, conf, state = find_website(row["name"], row["city"], ddgs)
                src = "sökning" if url else ""
                consecutive_errors = consecutive_errors + 1 if state == "error" else 0
                time.sleep(search_pause if state != "error" else 10)
                if consecutive_errors == 5:
                    print("Sökmotorn svarar inte (5 fel i rad) – hoppar över sökning för resten. Använd Serper-nyckel.")
        if src == "PRH":  # PRH:s egen adress är bekräftad
            df.loc[i, ["website_final", "website_source", "website_confidence"]] = [url, src, conf]
        else:  # sökträff = bara kandidat tills den verifierats
            df.loc[i, ["website_candidate", "website_source", "website_confidence"]] = [url, src, conf]
        if url and conf == "high":
            targets[i] = url if url.startswith("http") else "https://" + url
        elif url:
            df.loc[i, "scrape_status"] = "osäker träff – kontrollera manuellt"
        elif use_search and row["name"] and state == "error":
            df.loc[i, "scrape_status"] = "sökning misslyckades – kör om"
        elif use_search:
            df.loc[i, "scrape_status"] = "saknar webbplats (sökt, inget hittat)"
        else:
            df.loc[i, "scrape_status"] = "saknar webbplats i PRH (ej sökt)"

    # Samma sida för flera olika bolag = troligen en katalog, inte bolagens egna sidor
    from collections import Counter
    host_counts = Counter(_host(u) for i, u in targets.items() if df.loc[i, "website_source"] == "sökning")
    for i, u in list(targets.items()):
        if df.loc[i, "website_source"] == "sökning" and host_counts[_host(u)] >= 2:
            df.loc[i, "website_confidence"] = "low"
            df.loc[i, "scrape_status"] = "osäker träff – samma sida för flera bolag (troligen katalog)"
            del targets[i]

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = dict(zip(targets, ex.map(scrape_site, targets.values())))
    for i, r in results.items():
        if df.loc[i, "website_source"] == "sökning" and r["scrape_status"] == "ok" \
                and not verify_company(df.loc[i, "name"], df.loc[i].get("business_id", ""), r.pop("_text", "")):
            df.loc[i, "website_confidence"] = "low"
            df.loc[i, "scrape_status"] = "osäker träff – kontrollera manuellt (sidan nämner inte bolaget)"
            continue  # släng uppgifterna: kan tillhöra annat bolag
        if df.loc[i, "website_source"] == "sökning" and r["scrape_status"] == "ok":
            df.loc[i, "website_final"] = df.loc[i, "website_candidate"]  # verifierad -> bekräftad
            df.loc[i, "website_candidate"] = ""
        df.loc[i, "email_generic"] = "; ".join(r["emails_generic"])
        df.loc[i, "email_personal"] = "; ".join(r["emails_personal"])
        df.loc[i, "phone"] = "; ".join(r["phones"])
        df.loc[i, "phone_mobile"] = "; ".join(r["phones_mobile"])
        df.loc[i, "about_text"] = r["about_text"]
        df.loc[i, "pages_visited"] = " | ".join(r["pages_visited"])
        df.loc[i, "scrape_status"] = r["scrape_status"]

    # bara bekräftat "saknar" när sökningen faktiskt gjordes och gav inget
    df["no_website_final"] = df["scrape_status"].str.startswith("saknar webbplats")
    df.loc[n:, "scrape_status"] = df.loc[n:, "scrape_status"].replace("", "ej berikad")
    return df
