"""Samma flöde som notebooken, som funktioner (används av Streamlit-appen)."""
from datetime import date, timedelta

import pandas as pd

from .ytj import YtjClient, flatten_company


def fetch_companies(tol: str, ort: str, form: str, days: int, max_per: int, client=None, log=print) -> pd.DataFrame:
    since = str(date.today() - timedelta(days=days)) if days else ""
    tols = [t.strip() for t in tol.split(",")] if tol else [""]
    orter = [o.strip() for o in ort.split(",")] if ort else [""]
    client, rows = client or YtjClient(), {}
    for t in tols:
        for o in orter:
            log(f"Söker TOL={t or '*'} ort={o or '*'} ...")
            for c in client.search(max_results=max_per, mainBusinessLine=t, location=o,
                                   companyForm=form, registrationDateStart=since):
                r = flatten_company(c)
                if t.isdigit() and not r["tol_code"].startswith(t):
                    continue
                if not r["end_date"]:
                    rows[r["business_id"]] = r
    return pd.DataFrame(rows.values())
