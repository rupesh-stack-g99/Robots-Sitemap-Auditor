
import streamlit as st
import requests
import pandas as pd
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urljoin, urlunparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import re

st.set_page_config(
    page_title="Growth99 Robots.txt & Sitemap Auditor",
    page_icon="🔎",
    layout="wide"
)

HEADERS = {"User-Agent": "Growth99SEOAuditBot/1.0"}
TIMEOUT = 15


# -----------------------------
# URL UTILITIES
# -----------------------------

def normalize(url):
    p = urlparse(url.strip())
    host = (p.hostname or "").lower()
    scheme = p.scheme.lower()
    path = re.sub(r"/+", "/", p.path or "/")

    if path != "/":
        path = path.rstrip("/")

    return urlunparse((scheme, host, path, "", p.query, ""))


def clean_base(value):
    value = value.strip()

    if not value:
        raise ValueError("Enter a website URL.")

    if not re.match(r"^https?://", value, re.I):
        value = "https://" + value

    p = urlparse(value)

    if not p.netloc:
        raise ValueError("Enter a valid website URL.")

    return f"{p.scheme}://{p.netloc}"


def get_text(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=TIMEOUT,
        allow_redirects=True
    )

    response.raise_for_status()

    return response.text, response.url, response.status_code


# -----------------------------
# ROBOTS.TXT AUDIT
# -----------------------------

def check_robots(base):

    url = urljoin(base + "/", "robots.txt")

    issues = []
    sitemap_directives = []

    try:

        response = requests.get(
            url,
            headers=HEADERS,
            timeout=TIMEOUT
        )

        if response.status_code != 200:

            issues.append({
                "Issue": "Robots.txt unavailable",
                "Source": "Robots.txt",
                "URL": url,
                "Status": response.status_code,
                "Details": f"Robots.txt returned HTTP {response.status_code}."
            })

        else:

            for line in response.text.splitlines():

                line = line.strip()

                if line.lower().startswith("sitemap:"):

                    sitemap_directives.append(
                        line.split(":", 1)[1].strip()
                    )

            if not response.text.strip():

                issues.append({
                    "Issue": "Robots.txt is empty",
                    "Source": "Robots.txt",
                    "URL": url,
                    "Status": 200,
                    "Details": "The file loaded but contains no directives."
                })

        response.close()

    except requests.RequestException as exc:

        issues.append({
            "Issue": "Robots.txt request failed",
            "Source": "Robots.txt",
            "URL": url,
            "Status": "",
            "Details": str(exc)
        })

    return issues, sitemap_directives


# -----------------------------
# XML SITEMAP AUDIT
# -----------------------------

def parse_xml_sitemap(url, seen=None, depth=0):

    if seen is None:
        seen = set()

    urls = []
    issues = []

    if url in seen or depth > 5:

        issues.append({
            "Issue": "Repeated sitemap reference or nesting limit",
            "Source": "XML Sitemap",
            "URL": url,
            "Status": "",
            "Details": "Repeated sitemap reference or excessive nesting."
        })

        return urls, issues

    seen.add(url)

    try:

        body, _, _ = get_text(url)

        root = ET.fromstring(body)

        root_type = root.tag.split("}")[-1].lower()

        if root_type == "sitemapindex":

            children = [
                loc.text.strip()
                for loc in root.findall(".//{*}sitemap/{*}loc")
                if loc.text and loc.text.strip()
            ]

            if not children:

                issues.append({
                    "Issue": "Empty XML sitemap index",
                    "Source": "XML Sitemap",
                    "URL": url,
                    "Status": "",
                    "Details": "No child sitemap URLs found."
                })

            for child in children:

                child_urls, child_issues = parse_xml_sitemap(
                    child, seen, depth + 1
                )

                urls.extend(child_urls)
                issues.extend(child_issues)

        elif root_type == "urlset":

            urls = [
                loc.text.strip()
                for loc in root.findall(".//{*}url/{*}loc")
                if loc.text and loc.text.strip()
            ]

            if not urls:

                issues.append({
                    "Issue": "XML sitemap contains no URLs",
                    "Source": "XML Sitemap",
                    "URL": url,
                    "Status": "",
                    "Details": "No loc URLs were found."
                })

        else:

            issues.append({
                "Issue": "Unexpected XML root element",
                "Source": "XML Sitemap",
                "URL": url,
                "Status": "",
                "Details": f"Unexpected root element: {root_type}."
            })

    except ET.ParseError as exc:

        issues.append({
            "Issue": "Invalid XML sitemap",
            "Source": "XML Sitemap",
            "URL": url,
            "Status": "",
            "Details": str(exc)
        })

    except requests.RequestException as exc:

        issues.append({
            "Issue": "XML sitemap unavailable",
            "Source": "XML Sitemap",
            "URL": url,
            "Status": "",
            "Details": str(exc)
        })

    except Exception as exc:

        issues.append({
            "Issue": "XML sitemap parsing error",
            "Source": "XML Sitemap",
            "URL": url,
            "Status": "",
            "Details": str(exc)
        })

    return urls, issues


# -----------------------------
# HTML SITEMAP AUDIT
# -----------------------------

def parse_html_sitemap(url):

    try:

        body, final_url, _ = get_text(url)

        soup = BeautifulSoup(body, "html.parser")

        links = []

        for anchor in soup.find_all("a", href=True):

            link = urljoin(final_url, anchor["href"].strip())

            if urlparse(link).scheme in ("http", "https"):
                links.append(link)

        if not links:

            return [], [{
                "Issue": "No links found in HTML sitemap",
                "Source": "HTML Sitemap",
                "URL": url,
                "Status": 200,
                "Details": "The page loaded but no HTTP/HTTPS links were found."
            }]

        return links, []

    except requests.RequestException as exc:

        return [], [{
            "Issue": "HTML sitemap unavailable",
            "Source": "HTML Sitemap",
            "URL": url,
            "Status": "",
            "Details": str(exc)
        }]


# -----------------------------
# DUPLICATE URL CHECK
# -----------------------------

def find_duplicates(urls, source):

    counts = Counter(normalize(url) for url in urls)

    issues = []

    for normalized_url, count in counts.items():

        if count > 1:

            originals = [
                url for url in urls
                if normalize(url) == normalized_url
            ]

            issues.append({
                "Issue": "Duplicate URL",
                "Source": source,
                "URL": normalized_url,
                "Status": "",
                "Details": f"Found {count} occurrences: " + " | ".join(originals)
            })

    return issues


# -----------------------------
# BROKEN URL & REDIRECT CHECK
# -----------------------------

def check_page_urls(urls, source, limit):

    unique_urls = list(dict.fromkeys(urls))

    urls_to_check = unique_urls[:limit]

    issues = []

    with ThreadPoolExecutor(max_workers=8) as executor:

        futures = {
            executor.submit(
                requests.get,
                url,
                headers=HEADERS,
                timeout=TIMEOUT,
                allow_redirects=True
            ): url

            for url in urls_to_check
        }

        for future in as_completed(futures):

            original_url = futures[future]

            try:

                response = future.result()

                status = response.status_code
                final_url = response.url

                response.close()

                if status >= 400:

                    issues.append({
                        "Issue": "Broken URL",
                        "Source": source,
                        "URL": original_url,
                        "Status": status,
                        "Details": f"URL returned HTTP {status}."
                    })

                elif normalize(original_url) != normalize(final_url):

                    issues.append({
                        "Issue": "Redirecting URL",
                        "Source": source,
                        "URL": original_url,
                        "Status": status,
                        "Details": f"Redirects to {final_url}."
                    })

            except requests.RequestException as exc:

                issues.append({
                    "Issue": "URL request failed",
                    "Source": source,
                    "URL": original_url,
                    "Status": "",
                    "Details": str(exc)
                })

    if len(unique_urls) > limit:

        issues.append({
            "Issue": "URL check limit reached",
            "Source": source,
            "URL": "",
            "Status": "",
            "Details": f"Checked {limit} of {len(unique_urls)} unique URLs."
        })

    return issues


# -----------------------------
# DASHBOARD
# -----------------------------

st.title("Growth99 Robots.txt & Sitemap Auditor")

st.caption(
    "Automated Robots.txt, XML Sitemap and HTML Sitemap validation."
)

with st.sidebar:

    st.header("Audit Settings")

    url_limit = st.number_input(
        "Maximum URLs to check per sitemap",
        min_value=10,
        max_value=10000,
        value=500,
        step=100
    )

    st.caption("Only detected issues are displayed.")


# -----------------------------
# INPUT
# -----------------------------

with st.form("audit_form"):

    website = st.text_input(
        "Website URL",
        placeholder="https://example.com"
    )

    xml_url_input = st.text_input(
        "XML Sitemap URL (Optional)",
        placeholder="Auto-detect from robots.txt or try /sitemap.xml"
    )

    html_url_input = st.text_input(
        "HTML Sitemap URL (Optional)",
        placeholder="Enter HTML sitemap URL"
    )

    submitted = st.form_submit_button(
        "Run Audit",
        type="primary",
        use_container_width=True
    )


# -----------------------------
# RUN AUDIT
# -----------------------------

if submitted:

    try:

        base = clean_base(website)

        # Robots audit

        with st.spinner("Checking Robots.txt..."):

            robots_issues, sitemap_directives = check_robots(base)

        # XML sitemap audit

        xml_targets = (
            [xml_url_input.strip()]
            if xml_url_input.strip()
            else (
                sitemap_directives
                if sitemap_directives
                else [urljoin(base + "/", "sitemap.xml")]
            )
        )

        xml_urls = []
        xml_issues = []

        with st.spinner("Checking XML Sitemap..."):

            for sitemap_url in dict.fromkeys(xml_targets):

                found_urls, found_issues = parse_xml_sitemap(
                    sitemap_url
                )

                xml_urls.extend(found_urls)
                xml_issues.extend(found_issues)

            xml_issues.extend(
                find_duplicates(xml_urls, "XML Sitemap")
            )

            xml_issues.extend(
                check_page_urls(
                    xml_urls,
                    "XML Sitemap",
                    int(url_limit)
                )
            )

        # HTML sitemap audit

        if html_url_input.strip():

            html_targets = [html_url_input.strip()]

        else:

            html_targets = [
                urljoin(base + "/", "sitemap/"),
                urljoin(base + "/", "sitemap.html")
            ]

        html_urls = []
        html_issues = []

        with st.spinner("Checking HTML Sitemap..."):

            for sitemap_url in dict.fromkeys(html_targets):

                found_urls, found_issues = parse_html_sitemap(
                    sitemap_url
                )

                html_urls.extend(found_urls)

                if html_url_input.strip():
                    html_issues.extend(found_issues)

            if not html_url_input.strip() and not html_urls:

                html_issues.append({
                    "Issue": "HTML sitemap not found",
                    "Source": "HTML Sitemap",
                    "URL": " | ".join(html_targets),
                    "Status": "",
                    "Details": "Neither default HTML sitemap path was found. Enter the correct URL if your site uses a custom path."
                })

            html_issues.extend(
                find_duplicates(html_urls, "HTML Sitemap")
            )

            html_issues.extend(
                check_page_urls(
                    html_urls,
                    "HTML Sitemap",
                    int(url_limit)
                )
            )

        # -----------------------------
        # TOP STATUS INDICATORS
        # -----------------------------

        st.subheader("Audit Status")

        col1, col2, col3 = st.columns(3)

        status_data = [
            ("Robots.txt", robots_issues),
            ("XML Sitemap", xml_issues),
            ("HTML Sitemap", html_issues)
        ]

        for column, (label, issue_list) in zip(
            [col1, col2, col3],
            status_data
        ):

            with column:

                if issue_list:

                    st.error(
                        f"🔴 {label}\n\nIssues Found: {len(issue_list)}"
                    )

                else:

                    st.success(
                        f"🟢 {label}\n\nOK"
                    )

        st.divider()

        # -----------------------------
        # ISSUES ONLY
        # -----------------------------

        all_issues = (
            robots_issues +
            xml_issues +
            html_issues
        )

        st.subheader("Detected Issues")

        if all_issues:

            st.warning(
                f"{len(all_issues)} issue(s) detected."
            )

            issues_df = pd.DataFrame(all_issues)

            columns = [
                "Issue",
                "Source",
                "URL",
                "Status",
                "Details"
            ]

            issues_df = issues_df[
                [col for col in columns if col in issues_df.columns]
            ]

            st.dataframe(
                issues_df,
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "Download Issues CSV",
                data=issues_df.to_csv(
                    index=False
                ).encode("utf-8-sig"),
                file_name="growth99-robots-sitemap-issues.csv",
                mime="text/csv"
            )

        else:

            st.success(
                "No issues found. Robots.txt, XML Sitemap, and HTML Sitemap checks passed."
            )

    except Exception as exc:

        st.error(
            f"Audit could not be completed: {exc}"
        )


st.divider()

st.caption(
    "Growth99 SEO Audit Tools | Run audits only on websites you are authorized to check."
)
