# Sitemap Checker for Google Sheets

A Google Apps Script that checks website sitemaps for 404 pages and duplicate URLs.

## Features
- Finds sitemaps through `robots.txt` or common sitemap paths, including sitemap indexes
- Reports 404/410 pages and other HTTP errors
- Flags a duplicate only when a URL repeats within the same sitemap file
- Marks results green (passed) or red (problem)
- Lists problem URLs in a `Sitemap Issues` tab
- Resumes automatically on long runs

## Sheet layout

| A | B | C |
|---|---|---|
| Projects | Website URL | SEO Team Lead |

The `Website URL` header in B1 is required. Data starts on row 2.

## Setup
1. In your Google Sheet, open **Extensions > Apps Script**.
2. Paste the contents of `Code.gs` and save.
3. Reload the sheet.
4. Open your projects tab and choose **Sitemap Checker > Check all websites**.
5. Approve the permissions. If the check does not start, run it from the menu again.

## Settings
Edit `CFG` at the top of `Code.gs` to change batch size, sitemap limit, trailing slash handling and colors.

## Limitations
- Soft 404s (error pages returning status 200) are not detected.
- Google Apps Script daily URL fetch quotas apply.
- Some website firewalls block Google requests and return 403.

## Streamlit app
`app.py` is a web version of the checker. It does not need Google Sheets. Paste website URLs, one per line.

Run locally:

    pip install -r requirements.txt
    streamlit run app.py

Deploy: push `app.py` and `requirements.txt` to GitHub, sign in at share.streamlit.io, create an app, pick this repository and set the main file to `app.py`.
