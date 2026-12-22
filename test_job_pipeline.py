import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from ai_processing import parse_with_retries
from job_store import can_reuse, job_key, load_jobs, merge_jobs, save_jobs


class TemporaryFailure(Exception):
    status_code = 429


class PipelineTests(unittest.TestCase):
    def test_preserves_existing_and_expires_known_deadlines(self):
        old = {
            "https://example.com/a": {"url": "https://example.com/a", "closing_date": "31-Dec-2026"},
            "https://example.com/b": {"url": "https://example.com/b", "closing_date": "20 Dec 2026"},
            "https://example.com/c": {"url": "https://example.com/c", "closing_date": ""},
        }
        new = {"url": "https://example.com/new", "closing_date": "2027-01-01"}
        merged = merge_jobs(old, [new], date(2026, 12, 22))
        self.assertEqual([j["url"] for j in merged], [
            "https://example.com/new", "https://example.com/a", "https://example.com/c"
        ])
        self.assertEqual(len(merge_jobs(old, [], date(2026, 12, 22))), 2)

    def test_cache_matches_metadata(self):
        job = {"url": "https://example.com/a", "job_title": "Developer",
               "company": "Acme", "closing_date": "31 Dec 2026"}
        cache = {job_key(job): job}
        self.assertTrue(can_reuse({**job, "url": job["url"] + "#details"}, cache))
        self.assertFalse(can_reuse({**job, "job_title": "Senior Developer"}, cache))

    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.json"
            job = {"url": "https://example.com/a"}
            self.assertEqual(load_jobs(path), {})
            save_jobs(path, [job])
            self.assertEqual(load_jobs(path), {job["url"]: job})
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                load_jobs(path)

    @patch("ai_processing.time.sleep")
    def test_retries_transient_then_succeeds(self, sleep):
        client = MagicMock()
        completion = MagicMock()
        completion.choices[0].message.content = json.dumps({
            "prettified_description": "Description", "tags": ["Java"], "summary": "Summary"
        })
        client.chat.completions.create.side_effect = [TemporaryFailure(), completion]
        self.assertEqual(parse_with_retries(client, "instruction", "text")["summary"], "Summary")
        self.assertEqual(client.chat.completions.create.call_count, 2)
        sleep.assert_called_once_with(15)

    @patch("ai_processing.time.sleep")
    def test_retries_are_bounded(self, sleep):
        client = MagicMock()
        client.chat.completions.create.side_effect = TemporaryFailure()
        with self.assertRaises(TemporaryFailure):
            parse_with_retries(client, "instruction", "text")
        self.assertEqual(client.chat.completions.create.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("ai_processing.time.sleep")
    def test_permanent_errors_do_not_retry(self, sleep):
        client = MagicMock()
        client.chat.completions.create.side_effect = ValueError("bad JSON")
        # Malformed model output is retried, while unexpected errors are not.
        client.chat.completions.create.side_effect = RuntimeError("permanent")
        with self.assertRaises(RuntimeError):
            parse_with_retries(client, "instruction", "text")
        self.assertEqual(client.chat.completions.create.call_count, 1)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
