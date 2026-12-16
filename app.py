import streamlit as st
import requests
import pandas as pd
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urljoin, urlunparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import re

st.set_page_config(page_title="Growth99 Robots.txt & Sitemap Auditor", page_icon="🔎", layout="wide")

HEADERS = {"User-Agent": "Growth99SEOAuditBot/1.0"}
TIMEOUT = 15

def base_url(value):
    value = value.strip()
    if not value:
        raise ValueError("Enter a website URL.")
    if not re.match(r"^https?://", value, re.I):
        value = "https://" + value
    p = urlparse(value)
    if not p.netloc:
        raise ValueError("Enter a valid domain.")
    return f"{p.scheme}://{p.netloc}"

def normalize(url):
    p = urlparse(url.strip())
    host = (p.hostname or "").lower()
    scheme = p.scheme.lower()
    path = re.sub(r"/+", "/", p.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunparse((scheme, host, path, "", p.query, ""))

def fetch(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        result = {"URL": url, "Status": r.status_code, "Final URL": r.url,
                  "Redirect": normalize(url) != normalize(r.url), "Error": ""}
        r.close()
        return result
    except requests.RequestException as e:
        return {"URL": url, "Status": None, "Final URL": "", "Redirect": False, "Error": str(e)}

def fetch_text(url):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    return r.text, r.url, r.status_code

def robots_check(base):
    url = urljoin(base + "/", "robots.txt")
    issues, sitemap_directives = [], []
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            issues.append({"Issue": "Robots.txt unavailable", "URL": url,
                           "Details": f"HTTP {r.status_code}"})
        else:
            for line in r.text.splitlines():
                line = line.strip()
                if line.lower().startswith("sitemap:"):
                    sitemap_directives.append(line.split(":", 1)[1].strip())
            if not r.text.strip():
                issues.append({"Issue": "Robots.txt is empty", "URL": url,
                               "Details": "The file returned HTTP 200 but contains no directives."})
        r.close()
    except requests.RequestException as e:
        issues.append({"Issue": "Robots.txt request failed", "URL": url, "Details": str(e)})
    return issues, sitemap_directives

def parse_xml(url, seen=None, depth=0):
    if seen is None:
        seen = set()
    urls, issues = [], []
    if url in seen or depth > 5:
        return urls, [{"Issue": "Repeated sitemap reference or nesting limit", "URL": url,
                       "Details": "The sitemap index references a sitemap repeatedly or is nested too deeply."}]
    seen.add(url)
    try:
        body, _, _ = fetch_text(url)
        root = ET.fromstring(body)
        kind = root.tag.split("}")[-1].lower()
        if kind == "sitemapindex":
            children = [x.text.strip() for x in root.findall(".//{*}sitemap/{*}loc") if x.text and x.text.strip()]
            if not children:
                issues.append({"Issue": "Empty XML sitemap index", "URL": url, "Details": "No child sitemap locations found."})
            for child in children:
                child_urls, child_issues = parse_xml(child, seen, depth + 1)
                urls.extend(child_urls)
                issues.extend(child_issues)
        elif kind == "urlset":
            urls = [x.text.strip() for x in root.findall(".//{*}url/{*}loc") if x.text and x.text.strip()]
            if not urls:
                issues.append({"Issue": "XML sitemap contains no URLs", "URL": url, "Details": "No loc elements found."})
        else:
            issues.append({"Issue": "Unexpected XML root element", "URL": url, "Details": f"Found root element: {kind}"})
    except ET.ParseError as e:
        issues.append({"Issue": "Invalid XML sitemap", "URL": url, "Details": str(e)})
    except requests.RequestException as e:
        issues.append({"Issue": "XML sitemap unavailable", "URL": url, "Details": str(e)})
    except Exception as e:
        issues.append({"Issue": "XML sitemap parsing error", "URL": url, "Details": str(e)})
    return urls, issues

def parse_html_sitemap(url):
    try:
        body, final_url, _ = fetch_text(url)
        soup = BeautifulSoup(body, "html.parser")
        links = []
        for a in soup.find_all("a", href=True):
            link = urljoin(final_url, a["href"].strip())
            if urlparse(link).scheme in ("http", "https"):
                links.append(link)
        if not links:
            return [], [{"Issue": "No links found in HTML sitemap", "URL": url,
                          "Details": "The page loaded, but no HTTP/HTTPS links were extracted."}]
        return links, []
    except requests.RequestException as e:
        return [], [{"Issue": "HTML sitemap unavailable", "URL": url, "Details": str(e)}]

def duplicates(urls, source):
    counts = Counter(normalize(u) for u in urls)
    rows = []
    for key, count in counts.items():
        if count > 1:
            originals = [u for u in urls if normalize(u) == key]
            rows.append({"Issue": "Duplicate URL", "Source": source, "URL": key,
                         "Occurrences": count, "Details": " | ".join(originals)})
    return rows

def check_urls(urls, source, limit):
    unique = list(dict.fromkeys(urls))[:limit]
    issues = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(fetch, u) for u in unique]
        for f in as_completed(futures):
            r = f.result()
            status = r["Status"]
            if r["Error"]:
                issues.append({"Issue": "URL request failed", "Source": source, "URL": r["URL"],
                               "Status": "", "Details": r["Error"]})
            elif status >= 400:
                issues.append({"Issue": "Broken URL", "Source": source, "URL": r["URL"],
                               "Status": status, "Details": f"HTTP {status}"})
            elif r["Redirect"]:
                issues.append({"Issue": "Redirecting URL", "Source": source, "URL": r["URL"],
                               "Status": status, "Details": f"Redirects to {r['Final URL']}"})
    if len(urls) > limit:
        issues.append({"Issue": "URL check limit reached", "Source": source, "URL": "",
                       "Status": "", "Details": f"Checked {limit} of {len(set(urls))} unique URLs. Increase the limit to check more."})
    return issues

st.title("Growth99 Robots.txt & Sitemap Auditor")
st.caption("Checks Robots.txt, XML sitemap, HTML sitemap, duplicate URLs, broken URLs, and redirects.")

with st.sidebar:
    st.header("Audit settings")
    limit = st.number_input("Maximum unique URLs to check per sitemap", min_value=10, max_value=10000,
                            value=500, step=100)
    st.caption("Successful checks are hidden. Only detected issues are displayed.")

with st.form("audit"):
    domain = st.text_input("Website URL", placeholder="https://example.com")
    xml_input = st.text_input("XML sitemap URL (optional)", placeholder="Auto-detect from robots.txt or try /sitemap.xml")
    html_input = st.text_input("HTML sitemap URL (optional)", placeholder="e.g. https://example.com/sitemap/")
    run = st.form_submit_button("Run Audit", type="primary", use_container_width=True)

if run:
    try:
        base = base_url(domain)
        all_issues = []

        with st.spinner("Checking Robots.txt..."):
            robot_issues, directives = robots_check(base)
            all_issues.extend(robot_issues)

        xml_urls = []
        xml_targets = [xml_input.strip()] if xml_input.strip() else (directives or [urljoin(base + "/", "sitemap.xml")])
        with st.spinner("Checking XML sitemap..."):
            for target in dict.fromkeys(xml_targets):
                found, problems = parse_xml(target)
                xml_urls.extend(found)
                all_issues.extend(problems)
            all_issues.extend(duplicates(xml_urls, "XML Sitemap"))
            all_issues.extend(check_urls(xml_urls, "XML Sitemap", int(limit)))

        html_urls = []
        html_targets = [html_input.strip()] if html_input.strip() else [
            urljoin(base + "/", "sitemap/"), urljoin(base + "/", "sitemap.html")
        ]
        with st.spinner("Checking HTML sitemap..."):
            successful_html_found = False
            for target in dict.fromkeys(html_targets):
                found, problems = parse_html_sitemap(target)
                if found:
                    successful_html_found = True
                    html_urls.extend(found)
                # If using automatic paths, report unavailable only if neither path works.
                if html_input.strip():
                    all_issues.extend(problems)
            if not html_input.strip() and not successful_html_found:
                all_issues.append({"Issue": "HTML sitemap not found", "Source": "HTML Sitemap",
                                   "URL": " | ".join(html_targets),
                                   "Details": "Neither default HTML sitemap path could be read. Enter the correct HTML sitemap URL if it uses a custom path."})
            all_issues.extend(duplicates(html_urls, "HTML Sitemap"))
            all_issues.extend(check_urls(html_urls, "HTML Sitemap", int(limit)))

        st.subheader("Audit results")
        if all_issues:
            st.error(f"{len(all_issues)} issue(s) detected")
            df = pd.DataFrame(all_issues)
            preferred = ["Issue", "Source", "URL", "Status", "Occurrences", "Details"]
            df = df[[c for c in preferred if c in df.columns]]
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.download_button("Download issues CSV", df.to_csv(index=False).encode("utf-8-sig"),
                               file_name="growth99-seo-audit-issues.csv", mime="text/csv")
        else:
            st.success("No issues found. Everything is working correctly!")

    except Exception as e:
        st.error(f"Audit could not be completed: {e}")

st.divider()
st.caption("Growth99 SEO Audit Tools | Run audits only on websites you are authorized to check.")
