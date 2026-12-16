"""Streamlit sitemap checker: finds 404 pages and duplicate URLs."""
import gzip
import html
import io
import ipaddress
import re
import socket
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

import pandas as pd
import requests
import streamlit as st

GREEN, RED = "#b7e1cd", "#f4c7c3"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SitemapChecker/1.0)"}
MAX_SITEMAPS = 200
COLUMNS = ["Projects", "Website URL", "SEO Team Lead"]


def is_public(url):
    """Block private and local addresses, since anyone can use a hosted app."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, None)
    except (OSError, UnicodeError):
        return False
    return all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def fetch(url, body=True):
    """GET a URL, checking every redirect. Returns (status, content); 0 = failed."""
    try:
        for _ in range(8):
            if not is_public(url):
                return 0, b""
            with requests.get(url, headers=HEADERS, timeout=20, stream=True,
                              allow_redirects=False) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers["location"])
                    continue
                return r.status_code, r.content if body else b""
    except (requests.RequestException, ValueError):
        pass
    return 0, b""


def read_sitemap(url):
    status, data = fetch(url)
    if status != 200:
        return None
    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError):
            return None
    text = data.decode("utf-8", errors="replace")
    return text if re.search(r"<(urlset|sitemapindex)", text, re.I) else None


def find_sitemaps(site):
    if re.search(r"\.xml(\.gz)?$", site, re.I):
        return [site]
    parts = urlsplit(site)
    origin = f"{parts.scheme}://{parts.netloc}"
    status, data = fetch(origin + "/robots.txt")
    if status == 200:
        listed = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", data.decode("utf-8", "replace"))
        if listed:
            return listed
    for path in ("/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml"):
        if read_sitemap(origin + path):
            return [origin + path]
    return []


def normalise(url, ignore_slash):
    parts = urlsplit(url.split("#")[0])
    path = parts.path.rstrip("/") if ignore_slash else parts.path
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}{query}"


def check_site(site, ignore_slash, progress):
    """Returns (summary, issues) for one website."""
    if not re.match(r"https?://", site, re.I):
        site = "https://" + site
    pending = find_sitemaps(site)
    if not pending:
        raise ValueError("No sitemap found")

    main, seen, urls, issues = pending[0], set(), {}, []
    total = duplicates = unreadable = 0
    while pending and len(seen) < MAX_SITEMAPS:
        sitemap = pending.pop(0)
        if sitemap in seen:
            continue
        seen.add(sitemap)
        xml = read_sitemap(sitemap)
        if xml is None:
            unreadable += 1
            issues.append(("Sitemap Error", sitemap, sitemap, "Could not read sitemap"))
            continue
        locs = [html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", x)).strip()
                for x in re.findall(r"<loc>(.*?)</loc>", xml, re.I | re.S)]
        locs = [u for u in locs if u]
        if re.search(r"<sitemapindex", xml, re.I):
            pending.extend(locs)
            continue

        total += len(locs)
        # Duplicates are counted within this one sitemap file only
        first = {}
        keys = [normalise(u, ignore_slash) for u in locs]
        for key, url in zip(keys, locs):
            first.setdefault(key, url)
            urls.setdefault(key, (url, sitemap))
        for key, count in Counter(keys).items():
            if count > 1:
                duplicates += 1
                issues.append(("Duplicate URL", first[key], sitemap, f"Listed {count} times"))

    if not total:
        raise ValueError("No URLs found in sitemap")

    not_found = other = 0
    items = list(urls.values())
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = pool.map(lambda item: fetch(item[0], body=False)[0], items)
        for n, ((url, sitemap), code) in enumerate(zip(items, codes), 1):
            progress.progress(n / len(items), text=f"Checking {n} of {len(items)} URLs")
            if code == 200:
                continue
            is_404 = code in (404, 410)
            not_found += is_404
            other += not is_404
            issues.append(("404 Page" if is_404 else "Other Error", url, sitemap,
                           f"HTTP {code}" if code else "No response"))

    clean = not (not_found or duplicates or other or unreadable)
    summary = {"Sitemap URL": main, "Total URLs": total, "404 Pages": not_found,
               "Duplicate URLs": duplicates, "Other Errors": other,
               "Status": "OK" if clean else "Issues found"}
    return summary, issues


def style(df):
    def colour(col):
        if col.name in ("404 Pages", "Duplicate URLs", "Other Errors"):
            return ["" if pd.isna(v) else f"background-color: {RED if v else GREEN}" for v in col]
        if col.name == "Status":
            return [f"background-color: {GREEN if v == 'OK' else RED}" for v in col]
        if col.name == "Issue":
            return [f"background-color: {RED}"] * len(col)
        return [""] * len(col)
    return df.style.apply(colour)


def to_excel(results, issues):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        style(results).to_excel(writer, sheet_name="Results", index=False)
        style(issues).to_excel(writer, sheet_name="Sitemap Issues", index=False)
    return buffer.getvalue()


def load_projects():
    """Projects come from an uploaded file or from pasted website URLs."""
    upload_tab, paste_tab = st.tabs(["Upload a file", "Paste URLs"])
    with upload_tab:
        file = st.file_uploader("CSV or Excel with Projects, Website URL, SEO Team Lead",
                                type=["csv", "xlsx"])
    with paste_tab:
        text = st.text_area("One website per line")

    if file:
        try:
            reader = pd.read_csv if file.name.lower().endswith(".csv") else pd.read_excel
            df = reader(file, dtype=str).fillna("")
        except Exception as error:
            st.error(f"Could not read the file: {error}")
            return pd.DataFrame(columns=COLUMNS)
        df.columns = df.columns.str.strip()
        if "Website URL" not in df.columns:
            st.error('The file needs a "Website URL" column.')
            return pd.DataFrame(columns=COLUMNS)
        df = df.reindex(columns=COLUMNS, fill_value="")
    else:
        sites = [s.strip() for s in text.splitlines() if s.strip()]
        df = pd.DataFrame({"Projects": sites, "Website URL": sites, "SEO Team Lead": ""})
    return df[df["Website URL"].astype(str).str.strip() != ""]


def main():
    st.set_page_config(page_title="Sitemap Checker", page_icon="🔍", layout="wide")
    st.title("Sitemap Checker")
    st.write("Find 404 pages and duplicate URLs in your website sitemaps.")

    projects = load_projects()
    ignore_slash = st.checkbox("Treat /page and /page/ as the same URL", value=True)

    if st.button("Check websites", type="primary", disabled=projects.empty):
        results, all_issues = [], []
        overall = st.empty()
        progress = st.empty()
        for n, row in enumerate(projects.to_dict("records"), 1):
            overall.write(f"Website {n} of {len(projects)}: {row['Website URL']}")
            try:
                summary, issues = check_site(row["Website URL"].strip(), ignore_slash, progress)
            except Exception as error:  # one bad site must not stop the rest
                summary, issues = {"Status": f"Failed: {error}"}, []
            results.append({**row, **summary})
            all_issues += [(row["Projects"], row["SEO Team Lead"], *i) for i in issues]
        overall.empty()
        progress.empty()

        table = pd.DataFrame(results, columns=COLUMNS + [
            "Sitemap URL", "Total URLs", "404 Pages", "Duplicate URLs",
            "Other Errors", "Status"])
        for col in ("Total URLs", "404 Pages", "Duplicate URLs", "Other Errors"):
            table[col] = table[col].astype("Int64")
        issue_table = pd.DataFrame(all_issues, columns=[
            "Project", "SEO Team Lead", "Issue", "URL", "Found in Sitemap", "Details"])
        st.session_state.report = (table, issue_table)

    if "report" in st.session_state:
        table, issue_table = st.session_state.report
        st.subheader("Results")
        st.dataframe(style(table), hide_index=True)
        st.subheader("Sitemap issues")
        if issue_table.empty:
            st.write("No issues to list.")
        else:
            st.dataframe(style(issue_table), hide_index=True)
        st.download_button("Download Excel report", to_excel(table, issue_table),
                           "sitemap_report.xlsx")


if __name__ == "__main__":
    main()
