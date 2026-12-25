"""Offline checks for the NYU website workflow. No API keys or browser required."""
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import requests

from news_bot.core import config, school_config
from news_bot.discovery import search_client
from news_bot.discovery.date_extractor import extract_ymd_from_text
from news_bot.discovery.sources import nyu_scrawler
from news_bot.processing import article_handler
from news_bot.utils import http_fetcher


NYU = school_config.SCHOOL_PROFILES["nyu"]
WSN = "https://nyunews.com/news/2026/12/11/"
LAW = "https://www.law.nyu.edu/news/one"


def page(url, html, status=200):
    return http_fetcher.FetchedPage(url, html.encode(), html, status, "requests")


def candidate(url):
    return {"title": "Test story", "url": url, "url_date": "2026-12-11"}


class NYUCollection(TestCase):
    def setUp(self):
        self.enterContext(patch.object(config, "NEWS_START_DATE", date(2026, 12, 10)))
        self.enterContext(patch.object(config, "RECENCY_THRESHOLD_DAYS", 7))
        self.enterContext(patch.object(config, "MAX_SEARCH_RESULTS_TO_PROCESS", 20))
        self.enterContext(patch.object(config, "MAX_CATEGORY_PAGES_TO_SCAN", 3))
        self.fetch = self.enterContext(patch.object(http_fetcher, "fetch_page"))
        self.notices = []

    def discover(self, urls, backup):
        with patch.object(search_client, "nyu_scan_archive_pages_for_date_range",
                          return_value=[candidate(url) for url in urls]), \
             patch.object(search_client, "nyu_scan_category_pages_for_links", return_value=[]), \
             patch.object(search_client, "nyu_scan_school_news_pages_for_date_range",
                          return_value=[candidate(url) for url in backup]) as scan:
            articles = search_client.find_relevant_articles(NYU, self.notices)
            self.assertEqual(scan.call_count, int(bool(self.notices)))
            return articles

    def test_partial_failure_keeps_student_news_without_redownloading(self):
        def response(url, **kw):
            if url.endswith("a/"):
                http_fetcher._raise_http_error(url, 403)
            return page(url, '<main>Ads<div class="sno-story-body-content"><p>'
                        + "News " * 100 + '</p></div></main>')
        self.fetch.side_effect = response
        articles = self.discover([WSN + "a/", WSN + "b/"], [LAW])
        self.assertEqual(self.notices, [])
        self.assertIsNone(article_handler.read_discovered_article(articles[0]))
        text = article_handler.read_discovered_article(articles[1])
        self.assertEqual(text.split(), ["News"] * 100)
        self.assertEqual(self.fetch.call_count, 2)

    def test_empty_html_is_not_a_readable_story(self):
        self.fetch.return_value = page(WSN + "a/", "<main>Loading</main>")
        found = self.discover([WSN + "a/"], [LAW, LAW])
        self.assertEqual([(a["url"], a["source_method"]) for a in found], [(LAW, "school_news_scan")])
        self.assertIn("no readable article text", self.notices[0])

    def test_list_of_links_cannot_substitute_for_article_text(self):
        url = WSN + "story/"
        self.fetch.return_value = page(url, "<body>" + "<a>Another headline</a>" * 100 + "</body>")
        self.assertIsNone(article_handler.fetch_and_extract_text(url))

    def test_blocked_article_probes_are_bounded(self):
        self.fetch.side_effect = lambda url, **kw: http_fetcher._raise_http_error(url, 403)
        found = self.discover([WSN + f"{i}/" for i in range(10)], [LAW])
        self.assertEqual(self.fetch.call_count, 3)
        self.assertEqual(found[0]["url"], LAW)
        self.assertIn("403", self.notices[0])

    def test_rate_limit_stops_probes_even_when_backup_empty(self):
        self.fetch.side_effect = lambda url, **kw: http_fetcher._raise_http_error(url, 429)
        self.assertEqual(self.discover([WSN + "a/", WSN + "b/"], []), [])
        self.fetch.assert_called_once()
        self.assertIn("429", self.notices[0])

    def test_no_new_articles_does_not_repeat_category_request(self):
        self.assertEqual(self.discover([], []), [])
        self.fetch.assert_not_called()
        self.assertIn("no dated articles", self.notices[0])

    def test_listing_error_is_distinct_from_quiet_week(self):
        self.fetch.side_effect = lambda url, **kw: http_fetcher._raise_http_error(url, 403)
        with patch.object(search_client, "nyu_scan_archive_pages_for_date_range", return_value=[]), \
             patch.object(search_client, "nyu_scan_school_news_pages_for_date_range", return_value=[candidate(LAW)]):
            found = search_client.find_relevant_articles(NYU, self.notices)
        self.fetch.assert_called_once()
        self.assertIn("403", self.notices[0])
        self.assertEqual(found[0]["url"], LAW)

    def test_wsn_new_path_and_date_window(self):
        html = ('<h2><a href="/nyunews/2026/12/15/example/">New story</a></h2>'
                '<h2><a href="/news/2026/12/09/old/">Old story</a></h2>'
                '<h2><a href="https://nyunews.com.example.org/news/2026/12/15/post/">Other site</a></h2>')
        self.fetch.return_value = page("https://nyunews.com/category/news/", html)
        found = nyu_scrawler.nyu_scan_category_pages_for_links()
        self.assertEqual([a["title"] for a in found], ["New story"])

    def test_school_date_and_pagination(self):
        law = next(s for s in NYU["school_news_pages"] if "law.nyu.edu" in s["url"])
        card = '<article><time>Dec. 11, 2026</time><a href="/news/one">One</a></article>'
        self.fetch.return_value = page(law["url"], card)
        found = nyu_scrawler.nyu_scan_school_news_pages_for_date_range
        with patch.dict(NYU, school_news_pages=[law]):
            self.assertEqual([a["url"] for a in found()], [LAW])
        self.assertEqual(self.fetch.call_count, 2)

    def scan_category(self, pages):
        """Scans a fake nyunews.com category whose page N links to the story dates in pages[N-1]."""
        def response(url, **kw):
            number = int(url.split("/page/")[1].strip("/")) if "/page/" in url else 1
            if number > len(pages):
                http_fetcher._raise_http_error(url, 404)
            if isinstance(pages[number - 1], Exception):
                raise pages[number - 1]
            return page(url, "".join(
                f'<h2><a href="/news/2026/12/{day}/story/">Story {day}</a></h2>' for day in pages[number - 1]))
        self.fetch.side_effect = response
        errors = []
        return [a["title"] for a in nyu_scrawler.nyu_scan_category_pages_for_links(errors)], errors

    def test_past_range_pages_beyond_newer_stories(self):
        self.assertEqual(self.scan_category([["20", "19"], ["18", "12"], ["05"]]), (["Story 12"], []))

    def test_one_bad_listing_page_does_not_end_the_scan(self):
        found, errors = self.scan_category([["15"], requests.Timeout("slow"), ["12"]])
        self.assertEqual((found, errors), (["Story 15", "Story 12"], ["Timeout"]))

    def test_photo_posts_do_not_hide_later_stories(self):
        self.fetch.side_effect = lambda url, **kw: page(
            url, '<div class="sno-story-body-content"><p>' + "News " * (100 if url.endswith("4/") else 5) + "</p></div>")
        found = self.discover([WSN + f"{i}/" for i in range(6)], [LAW])
        self.assertEqual(self.notices, [])
        self.assertEqual({a["source_method"] for a in found}, {"archive_scan"})

    def test_story_text_is_found_whichever_element_holds_it(self):
        story = "<p>" + "News " * 40 + "</p>"
        long_story = "<p>" + "News " * 100 + "</p>"
        box = '<div class="sno-story-body-content">{}</div>'
        for html, words in (
            (box.format(story), 40),
            (box.format("<p>Photo by A. Student</p>") + box.format(story), 40),
            ("<article>" + box.format("") + long_story + "</article>", 100),
        ):
            with self.subTest(words=words, html=html[:60]):
                self.fetch.return_value = page(WSN + "a/", html)
                self.assertEqual(len(article_handler.fetch_and_extract_text(WSN + "a/").split()), words)

    def test_unreadable_school_sites_are_reported(self):
        self.fetch.side_effect = lambda url, **kw: http_fetcher._raise_http_error(url, 403)
        self.assertEqual(search_client.find_relevant_articles(NYU, self.notices), [])
        self.assertIn("www.law.nyu.edu", self.notices[0])
        self.assertNotIn("No dated stories", self.notices[0])

    def test_pinned_story_gets_its_date_from_its_own_page(self):
        steinhardt = next(s for s in NYU["school_news_pages"] if "steinhardt" in s["url"])
        listing = ('<div class="card--featured"><a href="/news/pinned">Pinned</a></div>'
                   '<div class="card--featured"><a href="/news/old">Old</a></div>'
                   '<div class="card-refresh__content"><a href="/news/listed">Listed</a><time>December 11, 2026</time></div>')
        dates = {"pinned": "December 12, 2026", "old": "November 1, 2026"}
        self.fetch.side_effect = lambda url, **kw: page(url, next(
            (f'<div class="page-header__posted-date">\n  Posted {day}\n</div>' for name, day in dates.items() if url.endswith(name)), listing))
        with patch.dict(NYU, school_news_pages=[steinhardt]):
            found = nyu_scrawler.nyu_scan_school_news_pages_for_date_range()
        self.assertEqual({(a["title"], a["url_date"]) for a in found},
                         {("Listed", "2026-12-11"), ("Pinned", "2026-12-12")})

    def test_listing_date_wins_over_event_date_in_text(self):
        model = {"publication_date_str": "2026-11-09", "is_recent": "Before range", "is_within_range": False}
        for method, expected in (("school_news_scan", ("2026-12-11", True)), ("archive_scan", ("2026-11-09", False))):
            with patch.object(article_handler, "verify_article_with_gemini", return_value=dict(model)):
                got = article_handler.verify_discovered_article(NYU, {**candidate(LAW), "source_method": method}, "text")
            self.assertEqual((got["publication_date_str"], got["is_within_range"]), expected)

    def test_abbreviated_dates(self):
        for text in ("Dec. 18, 2026", "DEC. 18, 2026", "DEC 18, 2026"):
            self.assertEqual(extract_ymd_from_text(text), "2026-12-18")
        self.assertEqual(extract_ymd_from_text("SEPT 3, 2026"), "2026-09-03")

    def test_story_with_a_bad_url_date_is_still_verified(self):
        bad = "https://nyunews.com/news/2026/20/26/story/"
        for errors, expected in (([], "had no dated articles"), (["Timeout"], "Part of the nyunews.com article list")):
            def scan(found):
                found.extend(errors)
                return [{**candidate(bad), "url_date": None}]
            notices = []
            with patch.object(config, "NEWS_START_DATE", None), \
                 patch.object(search_client, "nyu_scan_archive_pages_for_date_range", return_value=[]), \
                 patch.object(search_client, "nyu_scan_category_pages_for_links", side_effect=scan), \
                 patch.object(search_client, "nyu_scan_school_news_pages_for_date_range", return_value=[candidate(LAW)]):
                found = search_client.find_relevant_articles(NYU, notices)
            self.assertEqual({(a["url"], a["source_method"]) for a in found},
                             {(LAW, "school_news_scan"), (bad, "category_scan")})
            self.assertIn(expected, notices[0])
            self.assertIn("(1 candidates)", notices[0])
            self.assertIn("without a valid date: 1", notices[0])

    def test_undated_links_are_dropped_when_the_site_is_blocked(self):
        self.fetch.side_effect = lambda url, **kw: http_fetcher._raise_http_error(url, 403)
        undated = {**candidate("https://nyunews.com/news/2026/20/26/story/"), "url_date": None}
        with patch.object(config, "NEWS_START_DATE", None), \
             patch.object(search_client, "nyu_scan_archive_pages_for_date_range", return_value=[candidate(WSN + "a/")]), \
             patch.object(search_client, "nyu_scan_category_pages_for_links", return_value=[undated]), \
             patch.object(search_client, "nyu_scan_school_news_pages_for_date_range", return_value=[candidate(LAW)]):
            found = search_client.find_relevant_articles(NYU, self.notices)
        self.assertEqual([a["url"] for a in found], [LAW])
        self.assertIn("HTTP 403", self.notices[0])

    def test_google_intermediary_is_not_an_article(self):
        url = "https://news.google.com/rss/articles/example"
        self.fetch.return_value = page(url, "<body>Google News</body>")
        self.assertIsNone(article_handler.fetch_and_extract_text(url))

    def test_other_schools_do_not_trigger_nyu(self):
        with patch.object(search_client, "emory_scan_archive_pages_for_date_range", return_value=[]), \
             patch.object(search_client, "nyu_scan_school_news_pages_for_date_range") as scan:
            self.assertEqual(search_client.find_relevant_articles(school_config.SCHOOL_PROFILES["emory"]), [])
            scan.assert_not_called()
            self.fetch.assert_not_called()


class VerificationPages(TestCase):
    def test_nonempty_waf_page_does_not_pass_browser_retry(self):
        url = "https://www.nyu.edu/"
        waf = page(url, "<script>window.awsWafCookieDomainList = [];</script>", 202)
        with patch.object(http_fetcher, "_requests_fetch", return_value=waf), \
             patch.object(http_fetcher, "_playwright_fetch", return_value=waf) as browser:
            with self.assertRaises(requests.HTTPError) as error:
                http_fetcher.fetch_page(url, timeout=1)
        self.assertEqual(error.exception.response.status_code, 403)
        browser.assert_called_once()
