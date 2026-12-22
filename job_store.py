"""Persistence and URL-based reuse for published jobs."""

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urldefrag


def job_key(job):
    return urldefrag(str(job.get("url") or "").strip())[0].rstrip("/")


def load_jobs(path):
    path = Path(path)
    if not path.exists():
        return {}
    # Fail before scraping if the existing output cannot be read.
    with path.open(encoding="utf-8") as file:
        jobs = json.load(file)
    if not isinstance(jobs, list) or any(not isinstance(job, dict) for job in jobs):
        raise ValueError(f"{path} must contain a list of job objects")
    return {job_key(job): job for job in jobs if job_key(job)}


def can_reuse(job, cache):
    previous = cache.get(job_key(job))
    return previous is not None and all(
        str(previous.get(field) or "").strip() == str(job.get(field) or "").strip()
        for field in ("job_title", "company", "closing_date")
    )


def merge_jobs(previous, processed, today):
    """Keep prior results on failures and drop known expired jobs."""
    merged = {job_key(job): job for job in processed if job_key(job)}
    for key, job in previous.items():
        merged.setdefault(key, job)
    formats = ("%d %b %Y", "%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d")
    for key, job in list(merged.items()):
        for fmt in formats:
            try:
                closing = datetime.strptime(str(job.get("closing_date") or "").strip(), fmt).date()
            except ValueError:
                continue
            if closing < today:
                del merged[key]
            break
    return list(merged.values())


def save_jobs(path, jobs):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(jobs, file, indent=4)
    temporary.replace(path)
