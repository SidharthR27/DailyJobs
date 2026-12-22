import unittest
from datetime import date, datetime
from unittest.mock import MagicMock, patch

from infopark import fetch_jobs, parse_description, parse_listing


class InfoparkParsingTests(unittest.TestCase):
    def test_cards_dates_and_pagination(self):
        html = """
        <div class="company-area job-area">
          <p class="comp-name">Developer</p>
          <p class="job-comp-name">Acme</p>
          <div class="job-des"><span>Created Date: 22-Dec-2026</span></div>
          <div class="job-des"><span>End Date: 31-Dec-2026</span></div>
          <a class="job-apply" href="/jobs/acme/developer">Apply Now</a>
        </div>
        <div class="company-area job-area">
          <div class="job-des"><span>Created Date: 19-Dec-2026</span></div>
        </div>
        <ul class="pagination"><a class="next" href="?page=2">Next</a></ul>
        """
        jobs, pages, dates = parse_listing(html, date(2026, 12, 22))
        self.assertEqual(pages, 2)
        self.assertEqual(len(dates), 2)
        job = jobs["https://infopark.in/jobs/acme/developer"]
        self.assertEqual(job["title"], "Developer")
        self.assertEqual(job["company"], "Acme")
        self.assertEqual(job["last_date"], "31-Dec-2026")
        self.assertEqual(parse_listing(html, date(2026, 12, 25))[0], {})

    def test_description_ignores_hidden_duplicate(self):
        html = """
        <div class="job-description"><p>Build apps.</p><script>ignore()</script></div>
        <div class="job-description d-none">Duplicate</div>
        """
        self.assertEqual(parse_description(html), "Build apps.")
        self.assertEqual(parse_description("<p>No description</p>"), "")

    @patch("infopark.time.sleep")
    @patch("infopark.requests.Session")
    def test_ajax_listing_follows_rel_next(self, session_factory, sleep):
        created = datetime.today().strftime("%d-%b-%Y")
        card = f"""
        <div class="company-area job-area">
          <p class="comp-name">Developer</p>
          <p class="job-comp-name">Acme</p>
          <div class="job-des"><span>Created Date: {created}</span></div>
          <div class="job-des"><span>End Date: 31-Dec-2026</span></div>
          <a class="job-apply" href="/jobs/acme/developer">Apply</a>
        </div>
        """
        first = MagicMock()
        first.json.return_value = {
            "all_jobs": card + '<ul class="pagination"><a rel="next" href="?page=2">Next</a></ul>'
        }
        detail = MagicMock()
        detail.text = '<div class="job-description">Build apps.</div>'
        second = MagicMock()
        second.json.return_value = {"all_jobs": card}
        session = session_factory.return_value.__enter__.return_value
        session.get.side_effect = [first, detail, second]
        jobs = fetch_jobs()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["job_description"], "Build apps.")
        calls = session.get.call_args_list
        self.assertEqual(calls[0].kwargs["headers"]["X-Requested-With"], "XMLHttpRequest")
        self.assertNotIn("headers", calls[1].kwargs)
        self.assertEqual(calls[2].kwargs["params"]["page"], 2)


if __name__ == "__main__":
    unittest.main()
