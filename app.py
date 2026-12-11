"""mAIca Lead Finder – Streamlit-app. Starta: streamlit run app.py"""
import io

import pandas as pd
import streamlit as st

from maica.packages import MODELLER, PAKET
from maica.pipeline import fetch_companies

st.set_page_config(page_title="mAIca Lead Finder", page_icon="assets/icon.png", layout="wide")

st.markdown("""
<style>
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] {visibility: hidden; height: 0;}
.block-container {padding-top: 2rem; max-width: 1100px;}
h1, h2, h3 {font-family: Georgia, "Times New Roman", serif !important; color: #22344A; font-weight: 700;}
.stButton > button[kind="primary"], .stDownloadButton > button {border-radius: 12px; font-weight: 600; padding: .7rem 1rem;}
.stTextInput input, .stTextArea textarea, .stNumberInput input {border-radius: 10px;}
[data-testid="stCaptionContainer"] {color: #5C6B5F;}
</style>
""", unsafe_allow_html=True)


def header(sub: str) -> None:
    st.image("assets/logo.png", width=170)
    st.markdown("### Lead Finder · Finland")
    st.caption(sub)


def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "") or "")
    except Exception:
        return ""


# ---- Lösenord (skyddar dina API-nycklar om länken delas) ----
_pw = secret("APP_PASSWORD")
if _pw:
    if st.session_state.get("ok") is not True:
        header("Skriv lösenordet för att fortsätta.")
        inp = st.text_input("Lösenord", type="password")
        if inp and inp == _pw:
            st.session_state["ok"] = True
            st.rerun()
        elif inp:
            st.error("Fel lösenord")
        st.stop()

header("Hitta nya företag som passar din idealkund. Data från PRH/YTJ och bolagens egna webbplatser, betygsatt av AI.")

# ---- Val ----
paket = st.selectbox("Målgrupp", list(PAKET.keys()), index=4)
tol0, dagar0, icp0, offer0 = PAKET[paket]
c1, c2, c3 = st.columns(3)
ort = c1.text_input("Ort (flera med komma)", "Helsinki")
form = c2.text_input("Bolagsform", "OY")
dagar = c3.number_input("Nya senaste dagarna (0 = alla)", 0, 3650, dagar0)
tol = st.text_input("TOL-kod(er), tomt = alla branscher", tol0)
icp = st.text_area("Din idealkund (ICP)", icp0, height=70)
offer = st.text_area("Ditt erbjudande", offer0, height=90)
c4, c5, c6 = st.columns(3)
max_per = c4.number_input("Max bolag från PRH", 10, 2000, 200, step=10)
enrich_max = c5.number_input("Hitta hemsida för max", 0, 200, 30, step=5)
ai_max = c6.number_input("AI-analys för max (0 = hoppa över)", 0, 100, 5, step=1)
with st.expander("Avancerat"):
    modell = st.selectbox("Gemini-modell (första som fungerar används)", MODELLER)
    sprak = st.selectbox("Språk för AI-texter", ["svenska", "suomi", "English"])

serper, gemini = secret("SERPER_API_KEY"), secret("GEMINI_API_KEY")
if not serper:
    st.info("SERPER_API_KEY saknas i Secrets – hemsidesökning blir instabil.")
if ai_max and not gemini:
    st.warning("GEMINI_API_KEY saknas i Secrets – AI-analysen hoppas över.")


def run():
    log = st.empty()
    with st.status("Hämtar bolag från PRH …", expanded=True) as status:
        df = fetch_companies(tol, ort, form, int(dagar), int(max_per), log=lambda m: st.write(m))
        st.write(f"{len(df)} bolag hittades.")
        if df.empty:
            status.update(label="Inga bolag hittades", state="error")
            return None
        if enrich_max:
            from maica.enrich import SerperSearch, enrich_df
            status.update(label="Letar hemsidor och kontaktuppgifter …")
            df = enrich_df(df, max_n=int(enrich_max), use_search=True,
                           searcher=SerperSearch(serper) if serper else None)
        if ai_max and gemini:
            from maica.analyze import analyze_df, make_generate, pick_model
            status.update(label="AI-analys …")
            m = pick_model(gemini, [modell] + MODELLER)
            st.write(f"Modell: {m}")
            df = analyze_df(df, icp, offer, make_generate(gemini, m), max_n=int(ai_max), sprak=sprak)
        status.update(label="Klart", state="complete")
    return df


if st.button("▶ Kör sökning", type="primary", use_container_width=True):
    try:
        st.session_state["df"] = run()
    except Exception as e:
        st.error(f"Något gick fel: {e}")

df = st.session_state.get("df")
if isinstance(df, pd.DataFrame) and not df.empty:
    st.subheader(f"Resultat – {len(df)} bolag")
    f1, f2 = st.columns(2)
    only_nosite = f1.checkbox("Bara bolag som saknar webbplats")
    only_mail = f2.checkbox("Bara bolag med e-post")
    view = df
    if only_nosite and "no_website_final" in view:
        view = view[view["no_website_final"] == True]  # noqa: E712
    if only_mail and "email_generic" in view:
        view = view[view["email_generic"].astype(str) != ""]
    show = [c for c in ["name", "ai_betyg", "ai_motivering", "ai_saljargument", "ai_ringmanus", "city", "registration_date",
                        "website_final", "scrape_status", "email_generic", "phone", "source_url"] if c in view.columns]
    st.dataframe(view[show], use_container_width=True, hide_index=True)
    buf = io.BytesIO()
    view.to_excel(buf, index=False)
    d1, d2 = st.columns(2)
    d1.download_button("⬇ Excel", buf.getvalue(), "leads.xlsx", use_container_width=True)
    d2.download_button("⬇ CSV", view.to_csv(index=False).encode("utf-8-sig"), "leads.csv", use_container_width=True)
    st.caption("Källor: PRH/YTJ (avoindata.prh.fi, CC BY 4.0) och bolagens egna webbplatser (se pages_visited). "
               "Personliga e-postadresser (email_personal) bör inte användas utan laglig grund.")
