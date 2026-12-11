import pandas as pd
from streamlit.testing.v1 import AppTest


def test_app_runs_with_mocks(monkeypatch):
    import maica.pipeline as pl, maica.enrich as en, maica.analyze as an
    df = pd.DataFrame([{"business_id": "1", "name": "A Oy", "city": "Helsinki", "registration_date": "2026-10-01",
                        "source_url": "u", "website": "", "tol_code": "62010", "end_date": ""}])
    monkeypatch.setattr(pl, "fetch_companies", lambda *a, **k: df)
    monkeypatch.setattr(en, "enrich_df", lambda d, **k: d.assign(website_final="", scrape_status="saknar webbplats (sökt, inget hittat)",
                                                                  no_website_final=True, email_generic=""))
    at = AppTest.from_file(__import__("os").path.join(__import__("os").path.dirname(__file__), "..", "app.py"), default_timeout=30).run()
    assert not at.exception
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert len(at.dataframe) == 1
