import requests
import os
import time
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import json
import markdown
from groq import Groq
from ai_processing import parse_with_retries
from job_store import can_reuse, job_key, load_jobs, merge_jobs, save_jobs
import urllib3
from urllib3.exceptions import InsecureRequestWarning

urllib3.disable_warnings(InsecureRequestWarning)

def fetch_infopark_jobs(cache):
    from infopark import fetch_jobs

    global combined_new_jobs
    print("Fetching jobs from Infopark...")
    combined_new_jobs.extend(fetch_jobs(cache))


def fetch_technopark_jobs(cache):
    import json
    import requests
    from datetime import datetime
    from bs4 import BeautifulSoup

    global combined_new_jobs

    if_new_jobs = False
    print("🔎 Fetching jobs from Technopark...")

    today = datetime.today().date()

    header = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.8",
        "Referer": "https://technopark.in/job-search",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/138.0.0.0 Safari/537.36"
        ),
    }

    base_url = "https://technopark.in"
    all_jobs = []
    technopark_new_jobs = []

    # -----------------------------------------------------
    # 1. Fetch jobs from the paginated API
    # -----------------------------------------------------
    for i in range(1, 7):
        api_url = (
            f"{base_url}/api/paginated-jobs"
            f"?page={i}&search=&type="
        )

        try:
            page_response = requests.get(
                api_url,
                headers=header,
                timeout=20,
            )
            page_response.raise_for_status()

            payload = page_response.json()
            page_jobs = payload.get("data", [])

            if not page_jobs:
                break

            all_jobs.extend(page_jobs)

        except (requests.RequestException, ValueError, AttributeError) as exc:
            print(f"❌ Failed to fetch Technopark page {i}: {exc}")
            break

    print(f"📋 Retrieved {len(all_jobs)} jobs from Technopark.")

    # -----------------------------------------------------
    # 2. Select jobs posted within the last two days
    # -----------------------------------------------------
    for job in all_jobs:
        try:
            posted_date = datetime.strptime(
                job["posted_date"], "%Y-%m-%d"
            ).date()

            if abs((today - posted_date).days) > 2:
                continue

            job_id = job.get("id")
            company_data = job.get("company") or {}
            company_name = company_data.get("company", "Unknown Company")

            if not job_id:
                print("⚠️ Skipping a job without an ID.")
                continue

            closing_date_raw = job.get("closing_date", "")
            closing_date = ""

            if closing_date_raw:
                closing_date = datetime.strptime(
                    closing_date_raw, "%Y-%m-%d"
                ).strftime("%d %b %Y")

            technopark_new_jobs.append({
                "job_title": job.get("job_title", "Untitled Job"),
                "company": company_name.title(),
                "url": f"{base_url}/job-details/{job_id}",
                "location": "Technopark",
                "closing_date": closing_date,
                "posted_date": posted_date.strftime("%d %b %Y"),
            })

            if_new_jobs = True

        except (KeyError, TypeError, ValueError) as exc:
            print(f"⚠️ Skipping malformed job listing: {exc}")

    # -----------------------------------------------------
    # 3. Extract descriptions from the job-detail pages
    # -----------------------------------------------------
    for job in technopark_new_jobs:
        if can_reuse(job, cache):
            continue
        print(f"🔗 Visiting: {job['url']}")

        try:
            response = requests.get(
                job["url"],
                headers=header,
                timeout=20,
            )
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "html.parser")
            description = ""

            # The new website stores Inertia data on #app[data-page].
            app = soup.select_one("#app[data-page]")

            if app:
                raw_data = app.get("data-page")

                if raw_data:
                    try:
                        page_data = json.loads(raw_data)
                        props = page_data.get("props", {})
                        job_listing = props.get("jobListing") or {}

                        # Prefer the original HTML description.
                        description_html = job_listing.get(
                            "job_description", ""
                        )

                        if description_html:
                            desc_soup = BeautifulSoup(
                                description_html, "html.parser"
                            )

                            for tag in desc_soup.select(
                                "script, style"
                            ):
                                tag.decompose()

                            description = desc_soup.get_text(
                                "\n", strip=True
                            )

                        # Fallback to the plain-text description.
                        if not description:
                            description = job_listing.get(
                                "job_description_content", ""
                            )

                            if description:
                                description = BeautifulSoup(
                                    description, "html.parser"
                                ).get_text("\n", strip=True)

                    except (json.JSONDecodeError, TypeError, AttributeError) as exc:
                        print(
                            f"⚠️ Could not parse embedded job data: {exc}"
                        )

            # HTML fallback if embedded data extraction fails.
            if not description:
                description_div = soup.select_one(
                    ".jd-description-text"
                )

                if description_div:
                    description = description_div.get_text(
                        "\n", strip=True
                    )

            if description:
                job["job_description"] = description
                print(
                    f"✅ Extracted description for {job['job_title']} "
                    f"({len(description)} characters)"
                )
            else:
                job["job_description"] = ""
                print(
                    f"⚠️ No description found for {job['job_title']}"
                )

        except requests.RequestException as exc:
            job["job_description"] = ""
            print(f"❌ Failed to fetch {job['url']}: {exc}")

    # -----------------------------------------------------
    # 4. Add the new jobs to the combined results
    # -----------------------------------------------------
    if if_new_jobs:
        combined_new_jobs.extend(technopark_new_jobs)
        print(
            f"✅ Added {len(technopark_new_jobs)} Technopark jobs."
        )
    else:
        print("No new jobs at Technopark, exiting...")


def ai_parsing(cache):

    global combined_new_jobs
    global final_jobs_list
    # client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    print("Firing🔥 up the AI🌪️...")
    client = None
    seen = set()


    for job in combined_new_jobs:
        key = job_key(job)
        if not key or key in seen:
            continue
        seen.add(key)
        if can_reuse(job, cache):
            print(f"Reusing cached job: {job['job_title']}")
            continue
        structured_data = None
        try:
            messy_job_description = job.get("job_description", "")

            if not messy_job_description:
                print(f"⚠️ No job description found for {job['job_title']}. Skipping.")
                continue

            # 2. Refined System Instruction
            system_instruction = """
            You are an expert at parsing and structuring job descriptions.
            Your task is to analyze the user's job description text and convert it into a clean, well-structured JSON object. You MUST return ONLY a valid JSON object and nothing else.

            The JSON object must have three top-level keys: "prettified_description", "tags", and "summary".

            1.  **"prettified_description"**: This must be a single string. Reformat the entire original job description into a professional and easily readable text. Use markdown for formatting, such as headings (`##`), bolding (`**`), and bullet points (`- `). Ensure that ALL important information and details from the original text are preserved. Do not shorten or leave out any responsibilities, qualifications, or other details. Must include contact information if available.

            2.  **"tags"**: This must be an array of exactly 4 strings. The very first tag MUST be the required years of experience (e.g., "5+ Years", "2-4 Years"). The other three tags should be the most important technologies or skills mentioned.

            3.  **"summary"**: This must be a very concise, two-sentence summary of the job role, suitable for a quick preview, in max 25 words.
            """

            # 3. The API Call
            if client is None:
                client = Groq(api_key=os.environ["GEMINI_API_KEY"], max_retries=0)
            structured_data = parse_with_retries(
                client, system_instruction, messy_job_description
            )

            print(f"\n--- Parsed Job Data for {job['job_title']} ---")
            
            final_jobs_list.append({
                "job_title": job["job_title"],
                "company": job["company"],
                "url": job["url"],
                "location": job["location"],
                "closing_date": job["closing_date"],
                "job_description": markdown.markdown(structured_data.get('prettified_description', "")),
                "tags": structured_data.get('tags', []),
                "summary": structured_data.get('summary', "")
            })

            # 5. Rate Limiting
            time.sleep(14)

        except Exception as e:
            print(f"⚠️ Error parsing job {job['job_title']}: {e}")
            continue

def main():
    global combined_new_jobs
    global final_jobs_list
    combined_new_jobs = []
    final_jobs_list = []
    cache = load_jobs("jobs.json")
    fetch_infopark_jobs(cache)
    fetch_technopark_jobs(cache)
    ai_parsing(cache)
    jobs = merge_jobs(cache, final_jobs_list, datetime.today().date())
    save_jobs("jobs.json", jobs)

if __name__ == "__main__":
    main()
