"""Streamlit app for scraping and exploring Wuzzuf job listings."""

from pathlib import Path
from urllib.parse import quote_plus
import time

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
SAMPLE_CSV_PATH = BASE_DIR / "jops wuzzuf.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

st.set_page_config(
    page_title="Wuzzuf Job Listings Scraper",
    page_icon="💼",
    layout="wide",
)


def normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    """Standardize column names and clean minor formatting quirks."""
    rename_map = {
        "Jop title": "Job Title",
        "Job title": "Job Title",
        "Company name": "Company",
        "links": "Link",
        "Links": "Link",
    }
    df = df.rename(columns=rename_map).copy()
    if "Company" in df.columns:
        df["Company"] = (
            df["Company"].astype(str).str.strip().str.rstrip("-").str.strip()
        )
    if "Link" in df.columns:
        df["Link"] = df["Link"].astype(str).str.strip().apply(
            lambda u: f"https://wuzzuf.net{u}" if u.startswith("/") else u
        )
    return df


def scrape_wuzzuf(query: str, max_pages: int, progress_bar=None) -> tuple[pd.DataFrame, str | None]:
    """Scrape Wuzzuf search results for a given query across up to max_pages."""
    rows: list[dict] = []
    encoded_q = quote_plus(query.strip())

    for page_num in range(max_pages):
        url = f"https://wuzzuf.net/search/jobs/?a=navbg%7Cspbg&q={encoded_q}&start={page_num}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as exc:
            return pd.DataFrame(rows), f"Request failed on page {page_num + 1}: {exc}"

        soup = BeautifulSoup(resp.content, "lxml")

        # Check total job count if present
        strong_tag = soup.find("strong")
        if strong_tag:
            digits = "".join(ch for ch in strong_tag.text if ch.isdigit())
            if digits and page_num > int(digits) // 15:
                break

        job_titles = soup.find_all("h2", {"class": "css-m604qf"})
        company_names = soup.find_all("a", {"class": "css-17s97q8"})
        locations = soup.find_all("span", {"class": "css-5wys0k"})
        job_skills = soup.find_all("div", {"class": "css-y4udm8"})
        posted_new = soup.find_all("div", {"class": "css-4c4ojb"})
        posted_old = soup.find_all("div", {"class": "css-do6t5g"})
        posted = [*posted_new, *posted_old]

        # Fallback: parse generic job links if Wuzzuf updated hashed class names
        if not job_titles:
            job_titles = [
                h2 for h2 in soup.find_all("h2") if h2.find("a", href=True)
            ]

        if not job_titles:
            if page_num == 0:
                return (
                    pd.DataFrame(),
                    "No job cards were found. Wuzzuf may have changed its HTML structure "
                    "or temporarily blocked automated requests from this server IP. "
                    "You can still explore the saved dataset in the second tab.",
                )
            break

        for i, title_el in enumerate(job_titles):
            link_tag = title_el.find("a", href=True)
            href = link_tag["href"] if link_tag else ""
            if href.startswith("/"):
                href = f"https://wuzzuf.net{href}"

            company = (
                company_names[i].text.strip().rstrip("-").strip()
                if i < len(company_names)
                else "N/A"
            )
            loc = locations[i].text.strip() if i < len(locations) else "N/A"
            skills = (
                job_skills[i].text.replace(" · ", " / ").strip()
                if i < len(job_skills)
                else ""
            )
            date_str = posted[i].text.strip() if i < len(posted) else ""

            rows.append(
                {
                    "Job Title": title_el.text.strip(),
                    "Company": company,
                    "Location": loc,
                    "Posted": date_str,
                    "Skills": skills,
                    "Link": href,
                }
            )

        if progress_bar is not None:
            progress_bar.progress((page_num + 1) / max_pages)

        if page_num < max_pages - 1:
            time.sleep(0.5)

    return pd.DataFrame(rows), None


def render_results(df: pd.DataFrame, download_name: str, key_prefix: str) -> None:
    """Display KPIs, filters, interactive table, charts, and CSV download."""
    if df.empty:
        st.info("No rows to display.")
        return

    # Filter bar
    f1, f2 = st.columns([2, 1])
    with f1:
        keyword = st.text_input(
            "Filter by keyword (title, company, or skills)",
            key=f"{key_prefix}_kw",
            placeholder="e.g. Python, SQL, Power BI, Senior...",
        )
    with f2:
        locations = ["All"] + sorted(
            df["Location"].dropna().astype(str).unique().tolist()
        )
        selected_loc = st.selectbox(
            "Filter by location", locations, key=f"{key_prefix}_loc"
        )

    filtered = df.copy()
    if keyword.strip():
        mask = (
            filtered["Job Title"].astype(str).str.contains(keyword, case=False, na=False)
            | filtered["Company"].astype(str).str.contains(keyword, case=False, na=False)
            | filtered["Skills"].astype(str).str.contains(keyword, case=False, na=False)
        )
        filtered = filtered[mask]
    if selected_loc != "All":
        filtered = filtered[filtered["Location"].astype(str) == selected_loc]

    # Metrics
    m1, m2, m3 = st.columns(3)
    m1.metric("Job Listings", len(filtered))
    m2.metric("Unique Companies", filtered["Company"].nunique())
    m3.metric("Locations", filtered["Location"].nunique())

    # Table with clickable links
    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Link": st.column_config.LinkColumn("Job Link", display_text="Open ↗")
        },
    )

    csv_bytes = filtered.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        label="Download CSV",
        data=csv_bytes,
        file_name=download_name,
        mime="text/csv",
        key=f"{key_prefix}_dl",
    )

    # Quick visual breakdown
    if len(filtered) > 0:
        st.subheader("Quick Insights")
        c1, c2 = st.columns(2)
        with c1:
            st.caption("Top Hiring Companies")
            top_companies = filtered["Company"].value_counts().head(10)
            st.bar_chart(top_companies)
        with c2:
            st.caption("Top Job Locations")
            top_locs = filtered["Location"].value_counts().head(10)
            st.bar_chart(top_locs)


@st.cache_data
def load_sample_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    return normalize_df(df)


# --- UI ---
st.title("💼 Wuzzuf Job Listings Scraper & Explorer")
st.write(
    "Scrape live job listings from **Wuzzuf.net** or explore the pre-scraped Data Analyst dataset."
)

tab_live, tab_saved = st.tabs(["🔍 Live Scraper", "📊 Explore Saved Dataset"])

with tab_live:
    with st.form("scrape_form"):
        col_q, col_p = st.columns([3, 1])
        with col_q:
            query = st.text_input(
                "Job Search Query",
                value="data analyst",
                placeholder="e.g. data analyst, machine learning, python developer",
            )
        with col_p:
            max_pages = st.slider("Pages to scrape", min_value=1, max_value=5, value=2)

        run_scrape = st.form_submit_button("Scrape Wuzzuf", type="primary")

    if run_scrape:
        if not query.strip():
            st.warning("Please enter a job search query.")
        else:
            pbar = st.progress(0.0)
            with st.spinner(f"Scraping Wuzzuf for '{query}'..."):
                scraped_df, err = scrape_wuzzuf(query, max_pages, progress_bar=pbar)
            pbar.empty()
            if err:
                st.warning(err)
            st.session_state["scraped_df"] = scraped_df
            st.session_state["scraped_query"] = query

    if "scraped_df" in st.session_state and not st.session_state["scraped_df"].empty:
        q_slug = st.session_state.get("scraped_query", "jobs").replace(" ", "_")
        render_results(
            st.session_state["scraped_df"],
            download_name=f"wuzzuf_{q_slug}.csv",
            key_prefix="live",
        )

with tab_saved:
    if SAMPLE_CSV_PATH.exists():
        sample_df = load_sample_csv(SAMPLE_CSV_PATH)
        render_results(
            sample_df,
            download_name="wuzzuf_data_analyst_jobs.csv",
            key_prefix="saved",
        )
    else:
        st.info(
            "Place `jops wuzzuf.csv` in the same folder as `app.py` to enable the saved dataset explorer."
        )
