"""Tests for Workday pagination handling."""

import unittest
from unittest.mock import patch

from radar.http import FetchError
from radar.models import CompanyTarget
from radar.sources.workday import WorkdaySource, parse_posted


def _page(offset, total, count):
    postings = [
        {"title": f"Job {offset + i}", "locationsText": "Helsinki", "externalPath": f"/job/Helsinki/Job_{offset + i}"}
        for i in range(count)
    ]
    return {"total": total, "jobPostings": postings}


class TestWorkdaySource(unittest.TestCase):
    def _fetch(self, pages, extra=None):
        target = CompanyTarget(id="acme", name="Acme", ats="workday", board="acme", extra=extra or {})
        with patch("radar.sources.workday.http_get_json", side_effect=pages) as mock_get:
            jobs = WorkdaySource().fetch(target)
        return jobs, mock_get

    def test_total_only_reported_on_first_page(self):
        # Workday returns the real total on page one and 0 on later pages.
        pages = [_page(0, 50, 20), _page(20, 0, 20), _page(40, 0, 10)]
        jobs, mock_get = self._fetch(pages)
        self.assertEqual(len(jobs), 50)
        self.assertEqual(mock_get.call_count, 3)
        self.assertEqual(jobs[-1].id, "wd_acme_49")

    def test_max_jobs_caps_pages(self):
        pages = [_page(0, 500, 20), _page(20, 0, 20), _page(40, 0, 20)]
        jobs, mock_get = self._fetch(pages, extra={"max_jobs": 40})
        self.assertEqual(len(jobs), 40)
        self.assertEqual(mock_get.call_count, 2)

    def test_max_jobs_is_rounded_up_to_whole_pages(self):
        pages = [_page(0, 500, 20), _page(20, 0, 20), _page(40, 0, 20)]
        jobs, mock_get = self._fetch(pages, extra={"max_jobs": 30})
        self.assertEqual(len(jobs), 40)
        self.assertEqual(mock_get.call_count, 2)

    def test_posted_on_parsing(self):
        import datetime
        now = datetime.datetime(2026, 11, 12, 12, 0, 0)
        self.assertEqual(parse_posted("Posted Today", now), "2026-11-12 12:00:00")
        self.assertEqual(parse_posted("Posted Yesterday", now), "2026-11-11 12:00:00")
        self.assertEqual(parse_posted("Posted 5 Days Ago", now), "2026-11-07 12:00:00")
        self.assertEqual(parse_posted("Posted 30+ Days Ago", now), "2026-10-13 12:00:00")
        self.assertEqual(parse_posted("2026-10-01"), "2026-10-01 00:00:00")
        self.assertIsNone(parse_posted("nonsense"))

    def test_listing_posted_on_is_used_without_details(self):
        listing = {"total": 1, "jobPostings": [
            {"title": "Learning Specialist", "locationsText": "Helsinki",
             "externalPath": "/job/Helsinki/Learning_Specialist_R1", "postedOn": "Posted 2 Days Ago"}]}
        jobs, _ = self._fetch([listing])
        self.assertEqual(jobs[0].content, "")
        self.assertRegex(jobs[0].posted_date, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

    def _two_postings(self):
        return {"total": 2, "jobPostings": [
            {"title": "Learning Specialist", "locationsText": "Helsinki",
             "externalPath": "/job/Helsinki/Learning_Specialist_R1", "postedOn": "Posted Today"},
            {"title": "HR Specialist", "locationsText": "Tampere",
             "externalPath": "/job/Tampere/HR_Specialist_R2", "postedOn": "Posted Today"}]}

    def test_fetch_details(self):
        detail = {"jobPostingInfo": {"jobDescription": "<p>Design <b>learning</b> experiences.</p>",
                                     "timeType": "Full time", "posted": True,
                                     "startDate": "2026-11-10"}}
        jobs, mock_get = self._fetch([self._two_postings(), detail, detail],
                                     extra={"fetch_details": True, "detail_delay": 0})
        self.assertEqual(mock_get.call_count, 3)
        self.assertTrue(mock_get.call_args_list[1][0][0].endswith("/wday/cxs/acme/jobs/job/Helsinki/Learning_Specialist_R1"))
        self.assertEqual(jobs[0].content, "Full time\nDesign learning experiences.")
        self.assertEqual(jobs[0].posted_date, "2026-11-10 00:00:00")

    def test_max_details_caps_detail_requests(self):
        detail = {"jobPostingInfo": {"jobDescription": "Text", "timeType": "Full time"}}
        jobs, mock_get = self._fetch([self._two_postings(), detail],
                                     extra={"fetch_details": True, "max_details": 1, "detail_delay": 0})
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(jobs[0].content, "Full time\nText")
        self.assertEqual(jobs[1].content, "")

    def test_failed_detail_keeps_listing_job(self):
        jobs, _ = self._fetch([self._two_postings(), FetchError("boom"), FetchError("boom")],
                              extra={"fetch_details": True, "detail_delay": 0})
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].content, "")
        self.assertIsNotNone(jobs[0].posted_date)


if __name__ == "__main__":
    unittest.main()
