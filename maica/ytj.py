"""Klient för PRH:s öppna YTJ-API v3 (CC BY 4.0, ingen API-nyckel).

Dokumentation: https://avoindata.prh.fi/opendata-ytj-api/v3/schema?lang=en
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Iterator

import requests

BASE_URL = "https://avoindata.prh.fi/opendata-ytj-api/v3/companies"
PAGE_SIZE = 100  # fast sidstorlek i API:t, ingen size-parameter finns
USER_AGENT = "MaicaLeadFinder/0.1 (+https://maica.fi)"

# Språkkoder i PRH:s "descriptions": 1 = fi, 2 = sv, 3 = en
_LANG_ORDER = ("1", "fi", "2", "sv", "3", "en")


class YtjError(RuntimeError):
    pass


def _pick_description(descriptions: list[dict] | None) -> str:
    """Välj beskrivning på fi > sv > en, annars första tillgängliga."""
    if not descriptions:
        return ""
    by_lang = {str(d.get("languageCode", "")).lower(): d.get("description", "") for d in descriptions}
    for code in _LANG_ORDER:
        if by_lang.get(code):
            return by_lang[code]
    return next((d.get("description", "") for d in descriptions if d.get("description")), "")


def _current(items: list[dict] | None) -> dict:
    """Senaste post utan endDate (annars första)."""
    if not items:
        return {}
    open_items = [i for i in items if not i.get("endDate")]
    pool = open_items or items
    return sorted(pool, key=lambda i: i.get("registrationDate") or "", reverse=True)[0]


def flatten_company(c: dict, fetched_at: str | None = None) -> dict:
    """Plattar ut en Company från API:t till en rad. Tål saknade fält."""
    bid = (c.get("businessId") or {}).get("value", "")
    name = _current(c.get("names")).get("name", "")
    form = _current(c.get("companyForms"))
    mbl = c.get("mainBusinessLine") or {}
    website = ((c.get("website") or {}).get("url") or "").strip()

    # Besöksadress (type 1) före postadress (type 2) om båda finns
    addrs = sorted(c.get("addresses") or [], key=lambda a: a.get("type", 9))
    addr = addrs[0] if addrs else {}
    po = (addr.get("postOffices") or [{}])
    city_fi = next((p.get("city") for p in po if str(p.get("languageCode")) in ("1", "fi") and p.get("city")), None)
    city = city_fi or next((p.get("city") for p in po if p.get("city")), "")
    municipality_code = next((p.get("municipalityCode") for p in po if p.get("municipalityCode")), "")

    situations = [s.get("type") for s in (c.get("companySituations") or []) if not s.get("endDate")]

    return {
        "business_id": bid,
        "name": name,
        "company_form": _pick_description(form.get("descriptions")) or form.get("type", ""),
        "company_form_code": form.get("type", ""),
        "tol_code": mbl.get("type", ""),
        "tol_code_set": mbl.get("typeCodeSet", ""),
        "tol_text": _pick_description(mbl.get("descriptions")),
        "registration_date": c.get("registrationDate") or "",
        "end_date": c.get("endDate") or "",
        "status": c.get("status", ""),
        "trade_register_status": c.get("tradeRegisterStatus", ""),
        "situations": ",".join(s for s in situations if s),
        "city": city,
        "municipality_code": municipality_code,
        "street": addr.get("street", ""),
        "post_code": addr.get("postCode", ""),
        "website": website,
        "no_website": website == "",
        "source": "PRH/YTJ (CC BY 4.0)",
        "source_url": f"{BASE_URL}?businessId={bid}" if bid else "",
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


class YtjClient:
    def __init__(self, session: requests.Session | None = None, pause: float = 0.3, retries: int = 4):
        self.s = session or requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.pause = pause
        self.retries = retries

    def _get(self, params: dict) -> dict:
        for attempt in range(self.retries + 1):
            r = self.s.get(BASE_URL, params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** attempt)  # exponentiell backoff
                continue
            if r.status_code == 400:
                raise YtjError(f"Ogiltig förfrågan: {r.text[:300]}")
            r.raise_for_status()
            return r.json()
        raise YtjError(f"API:t svarade inte efter {self.retries} försök (senast {r.status_code}).")

    def search(self, *, max_results: int = 500, **filters) -> Iterator[dict]:
        """Itererar över råa företag. filters = API:ts parametrar (location, companyForm,
        mainBusinessLine, registrationDateStart/End, name, postCode, ...)."""
        params = {k: v for k, v in filters.items() if v not in (None, "")}
        first = self._get(params)
        total = int(first.get("totalResults", 0))
        pages = max(1, math.ceil(total / PAGE_SIZE))
        yielded = 0
        for page in range(1, pages + 1):
            data = first if page == 1 else self._get({**params, "page": page})
            for c in data.get("companies", []):
                yield c
                yielded += 1
                if yielded >= max_results:
                    return
            time.sleep(self.pause)
