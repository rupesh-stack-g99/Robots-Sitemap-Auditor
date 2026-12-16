import streamlit as st
import requests
import pandas as pd
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urlunparse, urljoin
from urllib.robotparser import RobotFileParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from datetime import datetime
import re

st.set_page_config(page_title="Growth99 Sitemap & Robots Auditor", page_icon="🔎", layout="wide")

HEADERS = {
    "User-Agent": "Growth99SEOAuditBot/1.0 (+https://growth99.com/)"
}

def clean_base(url):
    url = url.strip()
    if not url:
        raise ValueError("Please enter a website URL.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    if not parsed.netloc:
        raise ValueError("Please enter a valid domain, such as https://example.com")
    return f"{parsed.scheme}://{parsed.netloc}"

def normalize_url(url):
    """Normalize obvious URL variants while preserving query strings."""
    try:
        p = urlparse(url.strip())
        scheme = p.scheme.lower()
        host = (p.hostname or "").lower()
        if not scheme or not host:
            return url.strip()
        port = p.port
        if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
            netloc = f"{host}:{port}"
        else:
            netloc = host
        path = re.sub(r"/+", "/", p.path or "/")
        if path != "/":
            path = path.rstrip("/")
        return urlunparse((scheme, netloc, path, "", p.query, ""))
    except Exception:
        return url.strip()

def get_response(url, timeout):
    try:
        response = requests.get(
            url, headers=HEADERS, timeout=timeout, allow_redirects=True,
            stream=True
        )
        status = response.status_code
        final_url = response.url
        response.close()
        return {
            "url": url,
            "status": status,
            "final_url": final_url,
            "redirected": normalize_url(url) != normalize_url(final_url),
            "error": ""
        }
    except requests.RequestException as exc:
        return {
            "url": url, "status": None, "final_url": "",
            "redirected": False, "error": str(exc)[:250]
        }

def fetch_text(url, timeout):
    response = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    response.raise_for_status()
    return response.text, response.url, response.status_code

def get_robots(base, timeout):
    robots_url = urljoin(base + "/", "robots.txt")
    result = {
        "url": robots_url, "status": None, "exists": False,
        "sitemaps": [], "disallow_rules": [], "allow_rules": [],
        "parser": None, "message": ""
    }
    try:
        response = requests.get(robots_url, headers=HEADERS, timeout=timeout)
        result["status"] = response.status_code
        if response.status_code == 200:
            result["exists"] = True
            lines = response.text.splitlines()
            rp = RobotFileParser()
            rp.set_url(robots_url)
            rp.parse(lines)
            result["parser"] = rp
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or ":" not in stripped:
                    continue
                key, value = [x.strip() for x in stripped.split(":", 1)]
                if key.lower() == "sitemap" and value:
                    result["sitemaps"].append(value)
                elif key.lower() == "disallow" and value:
                    result["disallow_rules"].append(value)
                elif key.lower() == "allow" and value:
                    result["allow_rules"].append(value)
            result["message"] = "Robots.txt loaded successfully."
        else:
            result["message"] = f"Robots.txt returned HTTP {response.status_code}."
        response.close()
    except requests.RequestException as exc:
        result["message"] = f"Could not fetch robots.txt: {exc}"
    return result

def parse_xml_sitemap(sitemap_url, timeout, seen=None, depth=0):
    if seen is None:
        seen = set()
    if sitemap_url in seen or depth > 5:
        return [], [], [{"sitemap": sitemap_url, "issue": "Repeated sitemap reference or nesting limit reached."}]
    seen.add(sitemap_url)
    urls, child_sitemaps, issues = [], [], []
    try:
        xml_text, final_url, status = fetch_text(sitemap_url, timeout)
        root = ET.fromstring(xml_text)
        root_name = root.tag.split("}")[-1].lower()
        if root_name == "sitemapindex":
            for loc in root.findall(".//{*}sitemap/{*}loc"):
                if loc.text and loc.text.strip():
                    child_sitemaps.append(loc.text.strip())
            for child in child_sitemaps:
                child_urls, _, child_issues = parse_xml_sitemap(child, timeout, seen, depth + 1)
                urls.extend(child_urls)
                issues.extend(child_issues)
        elif root_name == "urlset":
            for loc in root.findall(".//{*}url/{*}loc"):
                if loc.text and loc.text.strip():
                    urls.append(loc.text.strip())
            if not urls:
                issues.append({"sitemap": sitemap_url, "issue": "Valid urlset found, but no <loc> URLs were extracted."})
        else:
            issues.append({"sitemap": sitemap_url, "issue": f"Unexpected XML root element: {root_name}"})
    except ET.ParseError as exc:
        issues.append({"sitemap": sitemap_url, "issue": f"Invalid XML: {exc}"})
    except requests.RequestException as exc:
        issues.append({"sitemap": sitemap_url, "issue": f"Could not fetch sitemap: {exc}"})
    except Exception as exc:
        issues.append({"sitemap": sitemap_url, "issue": str(exc)[:250]})
    return urls, child_sitemaps, issues

def parse_html_sitemap(html_url, timeout):
    try:
        html, final_url, status = fetch_text(html_url, timeout)
        soup = BeautifulSoup(html, "html.parser")
        found = []
        for a in soup.find_all("a", href=True):
            absolute = urljoin(final_url, a["href"].strip())
            parsed = urlparse(absolute)
            if parsed.scheme in ("http", "https") and parsed.netloc:
                found.append(absolute)
        return found, "", status, final_url
    except requests.RequestException as exc:
        return [], str(exc), None, html_url

def audit_urls(urls, timeout, workers, robot_parser=None):
    unique_urls = list(dict.fromkeys(u for u in urls if u))
    results = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(get_response, url, timeout): url for url in unique_urls}
        for future in as_completed(futures):
            row = future.result()
            row["robots_allowed"] = (
                robot_parser.can_fetch(HEADERS["User-Agent"], row["url"])
                if robot_parser else None
            )
            results.append(row)
    return pd.DataFrame(results).sort_values("url") if results else pd.DataFrame()

def duplicate_rows(urls):
    counts = Counter(normalize_url(u) for u in urls)
    duplicates = []
    for normalized, count in counts.items():
        if count > 1:
            originals = [u for u in urls if normalize_url(u) == normalized]
            duplicates.append({"normalized_url": normalized, "count": count, "source_urls": " | ".join(originals)})
    return pd.DataFrame(duplicates)

def status_summary(df):
    if df.empty:
        return {"checked": 0, "broken": 0, "redirects": 0, "ok": 0}
    broken = df["status"].isna() | (df["status"] >= 400)
    redirects = df["redirected"] | ((df["status"] >= 300) & (df["status"] < 400))
    ok = (df["status"] >= 200) & (df["status"] < 300)
    return {
        "checked": len(df),
        "broken": int(broken.sum()),
        "redirects": int(redirects.sum()),
        "ok": int(ok.sum())
    }

st.title("🔎 Growth99 SEO Audit Tools")
st.subheader("Robots.txt, XML Sitemap & HTML Sitemap Auditor")
st.caption("Check sitemap availability, XML validity, duplicate URLs, broken links, redirects, and robots.txt access rules.")

with st.sidebar:
    st.header("Audit settings")
    timeout = st.slider("Request timeout (seconds)", 5, 45, 15)
    workers = st.slider("Concurrent URL checks", 1, 20, 8)
    max_urls = st.number_input("Maximum URLs to check per sitemap type", min_value=10, max_value=5000, value=500, step=50)
    st.info("For large websites, start with a smaller URL limit. The tool sends requests to the URLs listed in the sitemaps.")

with st.form("audit_form"):
    website_input = st.text_input("Website domain", placeholder="https://example.com")
    col1, col2 = st.columns(2)
    with col1:
        xml_input = st.text_area(
            "XML sitemap URL(s) — one per line",
            placeholder="https://example.com/sitemap.xml"
        )
    with col2:
        html_input = st.text_area(
            "HTML sitemap URL(s) — one per line",
            placeholder="https://example.com/sitemap/"
        )
    submitted = st.form_submit_button("🚀 Run SEO Audit", type="primary", use_container_width=True)

if submitted:
    try:
        base = clean_base(website_input)
        with st.spinner("Checking robots.txt and discovering sitemap URLs..."):
            robots = get_robots(base, timeout)
            xml_sitemaps = [x.strip() for x in xml_input.splitlines() if x.strip()]
            if not xml_sitemaps:
                xml_sitemaps = robots["sitemaps"] or [urljoin(base + "/", "sitemap.xml")]
            html_sitemaps = [x.strip() for x in html_input.splitlines() if x.strip()]
            if not html_sitemaps:
                html_sitemaps = [
                    urljoin(base + "/", "sitemap/"),
                    urljoin(base + "/", "sitemap.html")
                ]

        st.markdown("## 1. Robots.txt results")
        c1, c2, c3 = st.columns(3)
        c1.metric("HTTP status", robots["status"] if robots["status"] is not None else "Unavailable")
        c2.metric("File found", "Yes" if robots["exists"] else "No")
        c3.metric("Sitemap directives", len(robots["sitemaps"]))
        st.write(robots["message"])
        if robots["sitemaps"]:
            st.write("**Sitemap directives found:**")
            for item in robots["sitemaps"]:
                st.write(f"- {item}")
        if robots["disallow_rules"]:
            with st.expander(f"Disallow rules ({len(robots['disallow_rules'])})"):
                st.write(robots["disallow_rules"])
        if robots["allow_rules"]:
            with st.expander(f"Allow rules ({len(robots['allow_rules'])})"):
                st.write(robots["allow_rules"])
        if not robots["exists"]:
            st.warning("Robots.txt was not confirmed as available. Review the HTTP status and server response.")

        st.markdown("## 2. XML sitemap results")
        all_xml_urls, xml_issues, discovered_children = [], [], []
        for sm in xml_sitemaps:
            urls, children, issues = parse_xml_sitemap(sm, timeout)
            all_xml_urls.extend(urls)
            discovered_children.extend(children)
            xml_issues.extend(issues)

        xml_duplicates = duplicate_rows(all_xml_urls)
        xml_urls_to_check = list(dict.fromkeys(all_xml_urls))[:int(max_urls)]
        with st.spinner(f"Checking {len(xml_urls_to_check)} XML sitemap URLs..."):
            xml_audit = audit_urls(xml_urls_to_check, timeout, workers, robots["parser"])
        xs = status_summary(xml_audit)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("URLs found", len(all_xml_urls))
        c2.metric("Duplicates", int(xml_duplicates["count"].sum() - len(xml_duplicates)) if not xml_duplicates.empty else 0)
        c3.metric("Broken URLs", xs["broken"])
        c4.metric("Redirecting URLs", xs["redirects"])
        if len(all_xml_urls) > int(max_urls):
            st.warning(f"Only the first {int(max_urls)} unique XML URLs were checked. {len(all_xml_urls)} URLs were discovered.")
        if xml_issues:
            st.error("XML sitemap issues")
            st.dataframe(pd.DataFrame(xml_issues), use_container_width=True, hide_index=True)
        elif all_xml_urls:
            st.success("XML sitemap parsed successfully.")
        else:
            st.warning("No URLs were extracted from the supplied XML sitemap URL(s).")
        if not xml_duplicates.empty:
            st.warning("Duplicate URLs found in XML sitemap.")
            st.dataframe(xml_duplicates, use_container_width=True, hide_index=True)
        if not xml_audit.empty:
            with st.expander("XML URL status details", expanded=True):
                st.dataframe(xml_audit, use_container_width=True, hide_index=True)

        st.markdown("## 3. HTML sitemap results")
        all_html_urls, html_issues = [], []
        html_details = []
        for sm in html_sitemaps:
            found, error, status, final_url = parse_html_sitemap(sm, timeout)
            all_html_urls.extend(found)
            html_details.append({
                "HTML sitemap URL": sm,
                "HTTP status": status,
                "Final URL": final_url,
                "Links extracted": len(found),
                "Issue": error
            })
            if error:
                html_issues.append({"sitemap": sm, "issue": error})
        html_duplicates = duplicate_rows(all_html_urls)
        html_urls_to_check = list(dict.fromkeys(all_html_urls))[:int(max_urls)]
        with st.spinner(f"Checking {len(html_urls_to_check)} HTML sitemap links..."):
            html_audit = audit_urls(html_urls_to_check, timeout, workers, robots["parser"])
        hs = status_summary(html_audit)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Links found", len(all_html_urls))
        c2.metric("Duplicates", int(html_duplicates["count"].sum() - len(html_duplicates)) if not html_duplicates.empty else 0)
        c3.metric("Broken links", hs["broken"])
        c4.metric("Redirecting links", hs["redirects"])
        st.dataframe(pd.DataFrame(html_details), use_container_width=True, hide_index=True)
        if html_issues:
            st.warning("One or more HTML sitemap pages could not be fetched.")
            st.dataframe(pd.DataFrame(html_issues), use_container_width=True, hide_index=True)
        if not html_duplicates.empty:
            st.warning("Duplicate URLs found in HTML sitemap.")
            st.dataframe(html_duplicates, use_container_width=True, hide_index=True)
        if not html_audit.empty:
            with st.expander("HTML sitemap link status details", expanded=True):
                st.dataframe(html_audit, use_container_width=True, hide_index=True)

        st.markdown("## 4. Combined audit summary")
        total_checked = xs["checked"] + hs["checked"]
        total_broken = xs["broken"] + hs["broken"]
        total_redirects = xs["redirects"] + hs["redirects"]
        total_duplicates = (
            (int(xml_duplicates["count"].sum() - len(xml_duplicates)) if not xml_duplicates.empty else 0)
            + (int(html_duplicates["count"].sum() - len(html_duplicates)) if not html_duplicates.empty else 0)
        )
        summary = pd.DataFrame([
            {"Audit area": "Robots.txt", "Result": robots["message"]},
            {"Audit area": "XML sitemap", "Result": f"{len(all_xml_urls)} URLs found; {xs['broken']} broken; {xs['redirects']} redirects; {len(xml_issues)} sitemap parsing/fetch issues."},
            {"Audit area": "HTML sitemap", "Result": f"{len(all_html_urls)} links found; {hs['broken']} broken; {hs['redirects']} redirects; {len(html_issues)} fetch issues."},
            {"Audit area": "Duplicates", "Result": f"{total_duplicates} duplicate URL occurrences across the two sitemap types."}
        ])
        c1, c2, c3 = st.columns(3)
        c1.metric("Total URLs checked", total_checked)
        c2.metric("Total broken URLs", total_broken)
        c3.metric("Total duplicate occurrences", total_duplicates)
        st.dataframe(summary, use_container_width=True, hide_index=True)

        st.markdown("## 5. Download reports")
        reports = {
            "robots_summary.csv": pd.DataFrame([{
                "robots_url": robots["url"], "http_status": robots["status"],
                "exists": robots["exists"], "sitemap_directives": " | ".join(robots["sitemaps"]),
                "message": robots["message"]
            }]),
            "xml_url_status.csv": xml_audit,
            "xml_duplicates.csv": xml_duplicates,
            "xml_sitemap_issues.csv": pd.DataFrame(xml_issues),
            "html_url_status.csv": html_audit,
            "html_duplicates.csv": html_duplicates,
            "html_sitemap_details.csv": pd.DataFrame(html_details),
            "combined_summary.csv": summary
        }
        for filename, dataframe in reports.items():
            st.download_button(
                f"Download {filename}",
                dataframe.to_csv(index=False).encode("utf-8-sig"),
                file_name=filename,
                mime="text/csv",
                key=f"download_{filename}"
            )

        st.caption(f"Audit completed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}. HTTP checks reflect the website's response at the time of this audit.")
    except Exception as exc:
        st.error(f"Audit could not be completed: {exc}")

st.divider()
st.caption("Growth99 SEO Audit Tools | Use only on websites you are authorized to audit.")
