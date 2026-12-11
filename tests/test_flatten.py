"""Testar parsern mot skendata byggd efter PRH:s v3-schema (inget nätverk behövs)."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from maica.ytj import YtjClient, flatten_company, PAGE_SIZE

FULL = {
    "businessId": {"value": "1234567-8", "registrationDate": "2026-09-01"},
    "names": [
        {"name": "Gammalt Namn Oy", "type": "1", "registrationDate": "2020-01-01", "endDate": "2026-08-01"},
        {"name": "Testbolaget Oy", "type": "1", "registrationDate": "2026-08-01"},
    ],
    "mainBusinessLine": {"type": "62010", "descriptions": [
        {"languageCode": "3", "description": "Computer programming activities"},
        {"languageCode": "1", "description": "Ohjelmistojen suunnittelu ja valmistus"}]},
    "companyForms": [{"type": "16", "descriptions": [{"languageCode": "1", "description": "Osakeyhtiö"}]}],
    "website": {"url": "https://testbolaget.fi"},
    "addresses": [{"type": 2, "postCode": "00100", "street": "Postgatan 1", "postOffices": [{"city": "HELSINKI", "languageCode": "1", "municipalityCode": "091"}]},
                  {"type": 1, "postCode": "00200", "street": "Besöksgatan 2", "postOffices": [{"city": "HELSINKI", "languageCode": "1", "municipalityCode": "091"}]}],
    "registrationDate": "2026-09-01", "status": "2", "tradeRegisterStatus": "1",
}
MINIMAL = {"businessId": {"value": "7654321-0"}}  # nystartat bolag utan allt


def test_full():
    r = flatten_company(FULL, "T")
    assert r["name"] == "Testbolaget Oy"           # aktuellt namn, inte det gamla
    assert r["tol_text"].startswith("Ohjelmisto")  # finska prioriteras
    assert r["street"] == "Besöksgatan 2"          # besöksadress först
    assert r["no_website"] is False and r["website"] == "https://testbolaget.fi"
    assert r["source_url"].endswith("businessId=1234567-8")


def test_minimal_no_crash():
    r = flatten_company(MINIMAL)
    assert r["business_id"] == "7654321-0" and r["no_website"] is True and r["name"] == ""


class FakeSession:
    """Simulerar 250 träffar över 3 sidor."""
    def __init__(self): self.headers = {}; self.calls = []
    def get(self, url, params=None, timeout=0):
        self.calls.append(dict(params)); page = params.get("page", 1)
        n = {1: 100, 2: 100, 3: 50}[page]
        body = {"totalResults": 250, "companies": [{"businessId": {"value": f"{page}-{i}"}} for i in range(n)]}
        class R:
            status_code = 200
            def json(self): return body
            def raise_for_status(self): pass
        return R()


def test_pagination_and_max():
    s = FakeSession(); c = YtjClient(session=s, pause=0)
    assert len(list(c.search(max_results=10_000, location="Helsinki"))) == 250
    assert len(s.calls) == 3
    s2 = FakeSession(); c2 = YtjClient(session=s2, pause=0)
    assert len(list(c2.search(max_results=120))) == 120


if __name__ == "__main__":
    test_full(); test_minimal_no_crash(); test_pagination_and_max(); print("Alla tester OK")
