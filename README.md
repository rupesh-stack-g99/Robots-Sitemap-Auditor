# Growth99 SEO Audit Tools

A Streamlit app that checks:
- robots.txt availability, HTTP status, sitemap directives, Allow and Disallow rules
- XML sitemap and sitemap-index parsing
- HTML sitemap link extraction
- Duplicate URLs in XML and HTML sitemaps
- Broken URLs, HTTP errors, redirects, and robots.txt crawl permission for discovered URLs
- CSV downloads for audit results

## Run locally

```bash
git clone https://github.com/YOUR-USERNAME/growth99-seo-audit.git
cd growth99-seo-audit
pip install -r requirements.txt
streamlit run app.py
```

## Deploy with GitHub and Streamlit Community Cloud

1. Create a new GitHub repository.
2. Upload `app.py`, `requirements.txt`, `README.md`, and `.gitignore`.
3. Sign in to Streamlit Community Cloud using GitHub.
4. Select **Create app**, choose this repository, branch `main`, and file `app.py`.
5. Deploy.

## Notes and limitations

- The app checks the first configured number of unique URLs for each sitemap type. Increase the limit for larger sites.
- HTML sitemap defaults are `/sitemap/` and `/sitemap.html`. Enter the correct HTML sitemap URL if the site uses another path.
- XML sitemap defaults to the Sitemap directive in robots.txt; if none is present, it tries `/sitemap.xml`.
- A 403 response may be caused by bot protection, not necessarily a missing page.
- Redirects are reported separately from broken URLs. Review whether each redirect is intentional.
- Duplicate detection ignores URL fragments and normalizes host casing, default ports, repeated slashes, and trailing slashes; query strings are preserved.
- Robots.txt syntax checking is basic. This tool does not replace a full Googlebot rendering/crawl test.
- Run audits only for websites you are authorized to test. The app makes HTTP requests to the listed URLs.
