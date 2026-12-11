"""Offlinetester för V2 (mockad HTML, ingen nätverkstrafik)."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import pandas as pd
from maica import enrich as E

HOME = """<html><head><title>Testbolaget Oy – ohjelmistot</title>
<meta name="description" content="Rakennamme ohjelmistoja pk-yrityksille."></head>
<body><h1>Tervetuloa</h1><a href="/yhteystiedot">Yhteystiedot</a><footer>Y-tunnus 1234567-8</footer></body></html>"""
CONTACT = """<html><body>Soita: <a href="tel:+358 40 123 4567">+358 40 123 4567</a>, 09 123 4567.
Sähköposti: info@testbolaget.fi, matti.meikalainen@testbolaget.fi, logo@2x.png, Y-tunnus 0116297-6</body></html>"""

PAGES = {"https://testbolaget.fi/": (200, HOME), "https://testbolaget.fi/yhteystiedot": (200, CONTACT)}


def fake_fetch(url, session=None):
    if url.endswith("/robots.txt"):
        return (200, "User-agent: *\nDisallow: /privat/") if "testbolaget" in url else (404, "")
    return PAGES.get(url, (404, ""))


def test_extract_and_split(monkeypatch=None):
    E.fetch = fake_fetch; E._robots_cache.clear()
    r = E.scrape_site("https://testbolaget.fi/", pause=0)
    assert r["emails_generic"] == ["info@testbolaget.fi"], r
    assert r["emails_personal"] == ["matti.meikalainen@testbolaget.fi"]
    assert "+358401234567" in r["phones_mobile"] and "091234567" in r["phones"]
    assert not any("0116297" in p for p in r["phones"])  # Y-tunnus ej telefon
    assert len(r["pages_visited"]) == 2 and "ohjelmistoja" in r["about_text"]


def test_robots_block():
    E.fetch = lambda u, s=None: (200, "User-agent: *\nDisallow: /") if u.endswith("robots.txt") else (200, HOME)
    E._robots_cache.clear()
    assert E.scrape_site("https://x.fi/", pause=0)["scrape_status"] == "blockerad av robots.txt"


def test_name_match_and_skip():
    assert E.name_matches_host("Testbolaget Oy", "https://www.testbolaget.fi/")
    assert E.name_matches_host("Omena Solutions Oy", "https://omenasolutions.com")
    assert not E.name_matches_host("Avalah Oy", "https://random-site.fi")
    assert E._skip("https://www.finder.fi/xyz") and not E._skip("https://testbolaget.fi")


class FakeDDG:
    def text(self, q, region=None, max_results=8):
        if "Testbolaget" in q:
            return [{"href": "https://www.finder.fi/Testbolaget"}, {"href": "https://testbolaget.fi/om-oss"}]
        if "Gissning" in q:
            return [{"href": "https://helt-annat.fi/"}]
        return []


def test_find_website():
    assert E.find_website("Testbolaget Oy", "Helsinki", FakeDDG()) == ("https://testbolaget.fi/", "high", "ok")
    assert E.find_website("Gissning Oy", "Helsinki", FakeDDG()) == ("https://helt-annat.fi/", "low", "ok")
    assert E.find_website("Okänd Oy", "Helsinki", FakeDDG()) == ("", "", "none")
    class Boom:
        def text(self, *a, **k): raise RuntimeError("ratelimit")
    E.time.sleep = lambda s: None
    assert E.find_website("X Oy", "Y", Boom()) == ("", "", "error")
    assert E._skip("https://b2b.profinder.fi/haku/x") and E._skip("https://business.fi/companies/x")


def test_enrich_df_flow():
    E.fetch = fake_fetch; E._robots_cache.clear()
    E.time.sleep = lambda s: None
    import types
    sys.modules["ddgs"] = types.SimpleNamespace(DDGS=FakeDDG)
    df = pd.DataFrame([
        {"name": "Testbolaget Oy", "city": "Helsinki", "website": ""},
        {"name": "Gissning Oy", "city": "Espoo", "website": ""},
        {"name": "Okänd Oy", "city": "Vantaa", "website": ""},
    ])
    out = E.enrich_df(df, max_n=3)
    assert out.loc[0, "email_generic"] == "info@testbolaget.fi" and out.loc[0, "website_source"] == "sökning"
    assert out.loc[0, "website_final"] == "https://testbolaget.fi/" and out.loc[0, "website_candidate"] == ""
    assert out.loc[1, "website_final"] == "" and out.loc[1, "website_candidate"] == "https://helt-annat.fi/"
    assert out.loc[1, "scrape_status"].startswith("osäker")
    assert out.loc[2, "scrape_status"].startswith("saknar webbplats (sökt") and bool(out.loc[2, "no_website_final"])
    assert not bool(out.loc[1, "no_website_final"])  # osäker träff räknas inte som "saknar"


def test_serper_and_abort():
    import types
    class R:  # fejk-respons
        def __init__(s, code, js=None): s.status_code, s._js = code, js or {}
        def json(s): return s._js
        def raise_for_status(s): pass
    calls = []
    def post(url, headers=None, json=None, timeout=0):
        calls.append(json); return R(200, {"organic": [{"link": "https://www.finder.fi/x"}, {"link": "https://testbolaget.fi/"}]})
    E.requests.post = post
    assert E.find_website("Testbolaget Oy", "Helsinki", E.SerperSearch("k")) == ("https://testbolaget.fi/", "high", "ok")
    assert calls[0]["gl"] == "fi"
    E.requests.post = lambda *a, **k: R(401)
    try:
        E.find_website("X Oy", "Y", E.SerperSearch("fel")); assert False
    except E.SearchAuthError:
        pass
    # avbryt efter 5 fel i rad
    class Boom:
        n = 0
        def text(self, *a, **k): Boom.n += 1; raise RuntimeError("down")
    E.time.sleep = lambda s: None
    df = pd.DataFrame([{"name": f"B{i} Oy", "city": "H", "website": ""} for i in range(10)])
    out = E.enrich_df(df, max_n=10, searcher=Boom())
    assert (out["scrape_status"] == "sökning misslyckades – kör om").all()
    assert Boom.n == 5 * 3  # 5 bolag x 3 försök, resten hoppas över


def test_verify_and_filters():
    assert E.verify_company("Takko Technology Oy", "3333333-3", "Takko Fashion – muotia kaikille. asiakaspalvelu") is False
    assert E.verify_company("Omena Solutions Oy", "3647275-5", "Omena Hotels Helsinki") is False
    assert E.verify_company("Versoa Labs Oy", "1111111-1", "Versoa Labs builds AI") is True
    assert E.verify_company("Okänd Oy", "3647275-5", "Y-tunnus 3647275-5, Helsinki") is True
    assert E._skip("https://kontakto.fi/x") and E._skip("https://www.taloustutka.fi/")
    assert E._clean_phone("0600 555 222") == "" and E._clean_phone("010 372 0070") == "0103720070"


def test_repeated_host_is_directory():
    import types
    E.fetch = fake_fetch; E._robots_cache.clear(); E.time.sleep = lambda s: None
    class Dup:
        def text(self, q, region=None, max_results=10):
            return [{"href": "https://testbolaget.fi/"}] if "Testbolaget" in q or "Tvilling" in q else []
    df = pd.DataFrame([{"name": "Testbolaget Oy", "city": "H", "website": "", "business_id": "1234567-8"},
                       {"name": "Tvilling Testbolaget Oy", "city": "H", "website": "", "business_id": "9999999-9"}])
    out = E.enrich_df(df, max_n=2, searcher=Dup())
    assert out["scrape_status"].str.contains("flera bolag").all()
    assert (out["website_final"] == "").all() and (out["website_candidate"] != "").all()
    assert E._skip("https://yritys.wiki/buildfox") and E._skip("https://woorati.com/")


if __name__ == "__main__":
    test_repeated_host_is_directory(); print("OK test_repeated_host_is_directory")
    test_verify_and_filters(); print("OK test_verify_and_filters")
    test_serper_and_abort(); print("OK test_serper_and_abort")
    for t in (test_extract_and_split, test_robots_block, test_name_match_and_skip, test_find_website, test_enrich_df_flow):
        t(); print("OK", t.__name__)
