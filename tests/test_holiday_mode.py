"""Offline checks for holiday mode. No API keys or network required."""
import json
from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

from news_bot import main_orchestrator
from news_bot.core import config, school_config
from news_bot.discovery import holiday_search, search_client
from news_bot.utils import http_fetcher, openrouter_client

EMORY = school_config.SCHOOL_PROFILES["emory"]
STORY = "https://paper.example/story"
BODY = "<p>" + "Emory University students said so. " * 40 + "</p>"


def json_ld(**fields):
    return f'<script type="application/ld+json">{json.dumps(fields)}</script>'


def result(number, **fields):
    return {"title": f"Emory story {number}", "url": f"https://paper.example/{number}",
            "snippet": "About Emory University", "date": "2026-12-28T15:00:00Z", **fields}


class HolidayMode(TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, "NEWS_START_DATE", date(2026, 12, 24)))
        self.enterContext(patch.object(config, "RECENCY_THRESHOLD_DAYS", 7))
        self.enterContext(patch.object(config, "GEEKFLARE_API_KEY", "test-key"))
        self.enterContext(patch.object(config, "HOLIDAY_MAX_ARTICLES", 2))
        self.enterContext(patch.object(holiday_search.time, "sleep"))
        self.post = self.enterContext(patch.object(holiday_search.requests, "post"))
        self.model = self.enterContext(patch.object(openrouter_client, "generate_content"))
        self.fetch = self.enterContext(patch.object(http_fetcher, "fetch_page", side_effect=self.page))
        self.enterContext(patch.object(holiday_search.prompt_logger, "log_prompt"))
        self.html = {}
        self.notices = []

    def page(self, url, **kwargs):
        html = self.html.get(url) or json_ld(
            **{"@type": "NewsArticle", "datePublished": "2026-12-28T10:00:00-05:00"}) + BODY
        return http_fetcher.FetchedPage(url, html.encode(), html, 200, "requests")

    def search_returns(self, *results):
        self.post.return_value = Mock(status_code=201, json=lambda: {"data": list(results)})

    def published(self, html, url=STORY, search_date=date(2026, 12, 29)):
        return holiday_search._published_date(BeautifulSoup(html, "html.parser"), url, search_date)

    # --- Publication dates ---

    def test_old_page_that_search_calls_new_is_rejected(self):
        # The real case: a 2015 ESA story that the search dated 2026-12-29.
        self.assertIsNone(self.published("<h1>Greenland</h1><p>28 October 2015</p><p>December 29, 2026</p>"))
        self.assertIsNone(self.published(json_ld(**{"@type": "NewsArticle", "datePublished": "2015-10-28",
                                                    "dateModified": "2026-12-29"})))

    def test_conflicting_or_missing_dates_are_not_certain(self):
        old_meta = '<meta property="article:published_time" content="2026-11-02T09:00:00Z">'
        new_ld = json_ld(**{"@type": "Article", "datePublished": "2026-12-28"})
        self.assertIsNone(self.published(old_meta + new_ld))
        self.assertIsNone(self.published(new_ld, "https://paper.example/2026/11/02/story"))
        self.assertIsNone(self.published("<h1>Story</h1><p>No date here.</p>"))
        self.assertIsNone(self.published("<p>December 29, 2026</p>"))

    def test_declared_date_is_used_in_new_york_time(self):
        graph = {"@graph": [{"@type": "WebPage", "datePublished": "2019-01-01"},
                            {"@type": ["NewsArticle"], "datePublished": "2026-12-29T02:00:00Z"}]}
        self.assertEqual(self.published(json_ld(**graph)), date(2026, 12, 28))

    def test_date_under_the_headline_must_match_the_search(self):
        for shown in ("Dec. 28, 2026", "28 December 2026", "December 28, 2026"):
            self.assertEqual(self.published(f"<h1>Story</h1><p>By A. Writer, {shown}</p>"), date(2026, 12, 28), shown)
        self.assertIsNone(self.published("<h1>Story</h1><p>December 25, 2026</p>"))

    # --- Search and selection ---

    def test_search_keeps_only_dated_stories_that_name_the_school(self):
        self.search_returns(
            result(1), result(1), result(2, date=None), result(3, date="2026-12-20"),
            result(4, title="Georgia Tech news", snippet="Nothing else"), result(5, url="https://known.example/"),
        )
        stories, failures = holiday_search._search_stories(EMORY, {"https://known.example/"})
        self.assertEqual([story["url"] for story in stories], ["https://paper.example/1"])
        self.assertEqual(failures, [])
        self.assertEqual(self.post.call_count, len(holiday_search.SEARCHES))
        request = self.post.call_args.kwargs["json"]
        self.assertIn('"Emory University"', request["query"])
        self.assertLessEqual(len(request["excludeDomains"]), 20)  # more is refused with HTTP 400

    def test_stories_are_read_and_chosen_again_before_use(self):
        self.search_returns(result(1), result(2), result(3), result(4))
        self.html["https://paper.example/2"] = json_ld(**{"@type": "Article", "datePublished": "2015-10-28"}) + BODY
        self.html["https://paper.example/3"] = "<h1>Story</h1>" + BODY
        self.model.side_effect = ["Picks: 2, 3, 4, 1", "**Picks:** 2"]
        found = holiday_search.find_holiday_stories(EMORY, [], self.notices)
        self.assertEqual([story["url"] for story in found], ["https://paper.example/1"])
        self.assertTrue(found[0]["date_confirmed"])
        self.assertIn("students said so", found[0]["_prefetched_text"])
        self.assertEqual(self.notices, ["Holiday mode: 1 candidates (0 from school sources, 1 from news search)."])

    def test_page_checks_for_search_results(self):
        dated = json_ld(**{"@type": "Article", "datePublished": "2026-12-28"})
        cases = {
            "https://paper.example/teaser": (dated + "<p>" + "Emory University news again. " * 25 + "</p>", False),
            "https://paper.example/undated": ("<h1>Story</h1>" + BODY, False),
            STORY: ('<meta property="og:title" content="Emory  story in full">' + dated + BODY, True),
        }
        for url, (html, expected) in cases.items():
            self.html[url] = html
            story = {"title": "Emory story ...", "url": url, "url_date": "2026-12-28", "source_method": "holiday_search"}
            self.assertIs(holiday_search._check_page(story), expected, url)
        self.assertEqual(story["title"], "Emory story in full")

    def test_only_the_model_decides_what_is_relevant(self):
        self.search_returns(result(1), result(2), result(3))
        dated = json_ld(**{"@type": "Article", "datePublished": "2026-12-28"})
        self.html["https://paper.example/2"] = dated + "<p>" + "Students talked about campus life. " * 40 + "</p>"
        self.model.side_effect = ["Picks: 1, 2, 3", "Picks: 2, 1"]
        found = holiday_search.find_holiday_stories(EMORY, [], self.notices)
        # Its order is kept, and a story that never names the school isn't dropped by the code...
        self.assertEqual([story["url"][-1] for story in found], ["2", "1"])
        # ...but the model is told.
        final_prompt = self.model.call_args.args[0]
        self.assertIn("Emory story 2 - (names the school 0 times)", final_prompt)
        self.assertIn("Emory story 1 - (names the school 40 times)", final_prompt)

        self.model.side_effect = ["Picks: 1, 2, 3", "Picks: none"]
        self.assertEqual(holiday_search.find_holiday_stories(EMORY, [], self.notices), [])

    def test_problems_are_reported(self):
        self.post.side_effect = requests.exceptions.ConnectionError
        self.assertEqual(holiday_search.find_holiday_stories(EMORY, [], self.notices), [])
        self.assertIn("5 of 5 news searches failed (ConnectionError)", self.notices[0])
        self.model.assert_not_called()

        self.post.side_effect = None
        self.search_returns(result(1))
        self.model.return_value = "I cannot help with that"
        self.assertEqual(holiday_search.find_holiday_stories(EMORY, [], self.notices), [])
        self.assertIn("could not be selected", self.notices[1])

        self.post.reset_mock()
        with patch.object(config, "GEEKFLARE_API_KEY", ""):
            holiday_search.find_holiday_stories(EMORY, [], self.notices)
        self.post.assert_not_called()
        self.assertIn("GEEKFLARE_API_KEY is not set", self.notices[2])

    def test_rate_limited_search_is_retried_once(self):
        limited = Mock(status_code=429)
        limited.raise_for_status.side_effect = requests.exceptions.HTTPError
        self.post.side_effect = [limited, Mock(status_code=201, json=lambda: {"data": [result(1)]})]
        self.assertEqual(len(holiday_search._search("q", "us", 7)), 1)

    # --- The switch ---

    def test_search_only_runs_when_switched_on(self):
        school_stories = [
            {"title": "Dated", "url": "https://emorywheel.com/a", "snippet": "a", "url_date": "2026-12-28"},
            {"title": "Estimated", "url": "https://emorywheel.com/b", "snippet": "b", "url_date": "2026-12-28",
             "date_is_estimate": True},
            {"title": "Undated", "url": "https://emorywheel.com/c", "snippet": "c", "url_date": None},
        ]
        with patch.object(search_client, "emory_scan_archive_pages_for_date_range",
                          side_effect=lambda: [dict(story) for story in school_stories]), \
             patch.object(search_client, "find_holiday_stories", return_value=[]) as holiday:
            self.assertEqual(len(search_client.find_relevant_articles(EMORY)), 3)
            holiday.assert_not_called()
            self.assertEqual(search_client.find_relevant_articles(EMORY, self.notices, holiday_mode=True), [])
            self.assertEqual([story["title"] for story in holiday.call_args.args[1]], ["Dated"])

    def test_web_app_passes_the_switch_on(self):
        import app
        client = app.app.test_client()
        with patch.dict(app.app.config, LOGIN_DISABLED=True), patch.object(app, "current_user"), \
             patch.object(app, "create_task", return_value="t1"), patch.object(app, "log_user_activity"), \
             patch.object(app.threading, "Thread") as thread:
            for sent, expected in (({"holiday_mode": True}, True), ({"holiday_mode": False}, False), ({}, False)):
                response = client.post("/api/full-pipeline", json={"school": "emory", **sent})
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(thread.call_args.kwargs["args"], ("t1", "emory", expected))
        with patch.object(app, "update_task"), patch.object(
                main_orchestrator, "run_news_bot_for_school", return_value=(None, [])) as run:
            app.worker_full_pipeline("t1", "emory", True)
            self.assertIs(run.call_args.args[3], True)
