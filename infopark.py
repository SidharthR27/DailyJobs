"""Parse the public Infopark jobs listing and detail pages."""

import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from job_store import can_reuse, job_key

LISTING_URL = "https://infopark.in/companies-job"


def parse_listing(html, today):
    soup = BeautifulSoup(html, "html.parser")
    oldest = today - timedelta(days=2)
    jobs = {}
    dates = []
    for card in soup.select(".company-area.job-area"):
        title = card.select_one(".comp-name")
        company = card.select_one(".job-comp-name")
        link = card.select_one("a.job-apply[href]")
        labels = [span.get_text(" ", strip=True) for span in card.select(".job-des span")]
        created = next((s.split(":", 1)[1].strip() for s in labels
                        if s.startswith("Created Date:")), "")
        closing = next((s.split(":", 1)[1].strip() for s in labels
                        if s.startswith("End Date:")), "")
        try:
            posted = datetime.strptime(created, "%d-%b-%Y").date()
        except ValueError:
            continue
        dates.append(posted)
        if not (title and company and link and oldest <= posted <= today):
            continue
        url = urljoin(LISTING_URL, link["href"])
        jobs[url] = {
            "title": title.get_text(" ", strip=True),
            "company": company.get_text(" ", strip=True),
            "last_date": closing,
            "url": url,
        }
    pages = []
    for link in soup.select(".pagination a[href]"):
        page = parse_qs(urlparse(link["href"]).query).get("page", [""])[0]
        if page.isdigit():
            pages.append(int(page))
    return jobs, max(pages, default=1), dates


def parse_description(html):
    soup = BeautifulSoup(html, "html.parser")
    description = soup.select_one(".job-description:not(.d-none)")
    if not description:
        return ""
    for element in description.select("script, style, noscript"):
        element.decompose()
    return description.get_text("\n", strip=True).replace("\ufeff", "").strip()


def fetch_jobs(cache=None):
    cache = cache or {}
    results = []
    seen = set()
    today = datetime.today().date()
    page = 1
    with requests.Session() as session:
        session.headers.update({"User-Agent": "DailyJobs/1.0"})
        while True:
            print(f"Fetching Infopark listing page {page}...")
            try:
                response = session.get(
                    LISTING_URL, params={"page": page, "search": "", "sort": ""},
                    headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
                    timeout=30,
                )
                response.raise_for_status()
                data = response.json()
                html = data.get("all_jobs")
                if not isinstance(html, str):
                    print(f"Unexpected Infopark AJAX response on page {page}.")
                    break
            except (requests.RequestException, ValueError) as exc:
                print(f"Error fetching Infopark listing page {page}: {exc}")
                break
            jobs, _, dates = parse_listing(html, today)
            soup = BeautifulSoup(html, "html.parser")
            if not soup.select(".company-area.job-area"):
                if page == 1:
                    print("No Infopark job cards found; check the listing format.")
                break
            for url, job in jobs.items():
                key = job_key(job)
                if key in seen:
                    continue
                seen.add(key)
                result = {
                    "job_title": job["title"],
                    "company": job["company"],
                    "url": url,
                    "location": "Infopark",
                    "closing_date": job["last_date"],
                }
                if can_reuse(result, cache):
                    results.append(result)
                    continue
                try:
                    time.sleep(1)
                    detail = session.get(url, timeout=30)
                    detail.raise_for_status()
                    description = parse_description(detail.text)
                    if not description:
                        print(f"No Infopark description found for {url}")
                        continue
                    result["job_description"] = description
                    results.append(result)
                except requests.RequestException as exc:
                    print(f"Error fetching Infopark detail {url}: {exc}")
            # Pagination shows a sliding window of page numbers.
            next_link = soup.select_one('.pagination a[rel~="next"][href], .pagination a.next[href]')
            if not next_link:
                break
            next_page = parse_qs(urlparse(next_link["href"]).query).get("page", [""])[0]
            if not next_page.isdigit() or int(next_page) <= page:
                break
            # The default listing is newest first.
            if dates and max(dates) < today - timedelta(days=2):
                break
            page = int(next_page)
            time.sleep(1)
    return results
