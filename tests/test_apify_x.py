import unittest
from unittest.mock import patch

from lib.apify_x import (
    DEPTH_CONFIG,
    _parse_tweet,
    _safe_int,
    expand_apify_queries,
    parse_apify_response,
    search_x,
)


class TestExpandApifyQueries(unittest.TestCase):
    def test_quick_returns_one_query(self):
        queries = expand_apify_queries("latest trends in AI agents", "quick")
        self.assertEqual(len(queries), 1)

    def test_default_returns_up_to_two_queries(self):
        queries = expand_apify_queries("multi-agent systems research", "default")
        self.assertLessEqual(len(queries), 2)
        self.assertGreaterEqual(len(queries), 1)

    def test_deep_returns_up_to_three_queries(self):
        queries = expand_apify_queries("best AI coding assistants 2026", "deep")
        self.assertLessEqual(len(queries), 3)
        self.assertGreaterEqual(len(queries), 1)

    def test_single_word_topic(self):
        queries = expand_apify_queries("Bitcoin", "quick")
        self.assertEqual(len(queries), 1)
        self.assertIn("bitcoin", queries[0].lower())


class TestParseTweet(unittest.TestCase):
    def test_valid_tweet_apidojo_format(self):
        # apidojo/tweet-scraper output shape: full_text / id_str / created_at /
        # user.screen_name / *_count metrics.
        tweet = {
            "id_str": "123456",
            "full_text": "This is a test tweet about AI agents",
            "created_at": "Sun Jan 05 12:00:00 +0000 2026",
            "favorite_count": 42,
            "retweet_count": 10,
            "reply_count": 5,
            "quote_count": 2,
            "view_count": 5000,
            "bookmark_count": 8,
            "user": {"screen_name": "testuser", "name": "Test User"},
        }
        item = _parse_tweet(tweet, 0, "AI agents")
        self.assertIsNotNone(item)
        self.assertEqual(item["id"], "AP1")
        self.assertEqual(item["url"], "https://x.com/testuser/status/123456")
        self.assertEqual(item["author_handle"], "testuser")
        self.assertEqual(item["date"], "2026-01-05")
        self.assertEqual(item["engagement"]["likes"], 42)
        self.assertEqual(item["engagement"]["reposts"], 10)
        self.assertEqual(item["engagement"]["replies"], 5)
        self.assertEqual(item["engagement"]["quotes"], 2)
        self.assertEqual(item["engagement"]["views"], 5000)
        self.assertEqual(item["engagement"]["bookmarks"], 8)
        self.assertGreater(item["relevance"], 0)

    def test_alternate_camelcase_metric_spellings(self):
        tweet = {
            "id": "456",
            "text": "hello world",
            "created_at": "2026-03-15T12:00:00Z",
            "likeCount": 7,
            "retweetCount": 3,
            "replyCount": 1,
            "quoteCount": 0,
            "viewCount": 99,
            "bookmarkCount": 2,
            "author": {"username": "@someone"},
        }
        item = _parse_tweet(tweet, 0, "hello")
        self.assertIsNotNone(item)
        self.assertEqual(item["author_handle"], "someone")
        self.assertEqual(item["engagement"]["likes"], 7)
        self.assertEqual(item["date"], "2026-03-15")

    def test_missing_user_returns_none(self):
        tweet = {"id_str": "123", "full_text": "test"}
        item = _parse_tweet(tweet, 0, "test")
        self.assertIsNone(item)

    def test_at_prefix_stripped(self):
        tweet = {
            "id_str": "456",
            "full_text": "hello",
            "user": {"screen_name": "@someone"},
        }
        item = _parse_tweet(tweet, 0, "hello")
        self.assertIsNotNone(item)
        self.assertEqual(item["author_handle"], "someone")

    def test_zero_engagement_preserved(self):
        tweet = {
            "id_str": "789",
            "full_text": "zero counts",
            "created_at": "Mon Mar 01 00:00:00 +0000 2026",
            "favorite_count": 0,
            "retweet_count": 0,
            "reply_count": 0,
            "quote_count": 0,
            "view_count": 0,
            "bookmark_count": 0,
            "user": {"screen_name": "zero"},
        }
        item = _parse_tweet(tweet, 0, "zero")
        self.assertIsNotNone(item)
        self.assertEqual(item["engagement"]["likes"], 0)
        self.assertEqual(item["engagement"]["views"], 0)


class TestSafeInt(unittest.TestCase):
    def test_none_becomes_none(self):
        self.assertIsNone(_safe_int(None))

    def test_int_passthrough(self):
        self.assertEqual(_safe_int(42), 42)

    def test_numeric_string(self):
        self.assertEqual(_safe_int("42"), 42)

    def test_bad_value(self):
        self.assertIsNone(_safe_int("abc"))


class TestSearchX(unittest.TestCase):
    @patch("lib.apify_x.http.post")
    def test_no_token_returns_error(self, mock_post):
        result = search_x("test", "2026-01-01", "2026-03-01", token="")
        self.assertEqual(result["items"], [])
        self.assertIn("APIFY_API_TOKEN", result.get("error", ""))
        mock_post.assert_not_called()

    @patch("lib.apify_x.http.post")
    def test_list_response_parses_items(self, mock_post):
        mock_post.return_value = [
            {
                "id_str": "1",
                "full_text": "about ai agents",
                "created_at": "Tue Feb 01 00:00:00 +0000 2026",
                "favorite_count": 5,
                "user": {"screen_name": "a"},
            },
            {
                "id_str": "2",
                "full_text": "more ai agents talk",
                "created_at": "Tue Feb 02 00:00:00 +0000 2026",
                "favorite_count": 9,
                "user": {"screen_name": "b"},
            },
        ]
        result = search_x("AI agents", "2026-01-01", "2026-03-01", token="key")
        self.assertEqual(len(result["items"]), 2)
        self.assertEqual(result["items"][0]["author_handle"], "a")
        self.assertEqual(result["items"][1]["author_handle"], "b")
        # The sync-run POST carries the actor input with searchTerms + dates.
        posted_url = mock_post.call_args[0][0]
        self.assertIn("apidojo~tweet-scraper", posted_url)
        self.assertIn("run-sync-get-dataset-items", posted_url)
        body = mock_post.call_args[0][1]
        self.assertEqual(body["searchTerms"], ["ai agents"])
        self.assertEqual(body["start"], "2026-01-01")
        self.assertEqual(body["end"], "2026-03-01")

    @patch("lib.apify_x.http.post")
    def test_dict_response_with_items(self, mock_post):
        mock_post.return_value = {
            "items": [{
                "id_str": "1",
                "full_text": "one item",
                "user": {"screen_name": "a"},
            }]
        }
        result = search_x("test", "2026-01-01", "2026-03-01", token="key")
        self.assertEqual(len(result["items"]), 1)

    @patch("lib.apify_x.http.post")
    def test_auth_error_returns_error(self, mock_post):
        from lib import http as http_mod
        mock_post.side_effect = http_mod.HTTPError("Unauthorized", status_code=401)
        result = search_x("test", "2026-01-01", "2026-03-01", token="bad-key")
        self.assertEqual(result["items"], [])
        self.assertIn("auth failed", result.get("error", ""))

    @patch("lib.apify_x.http.post")
    def test_rate_limit_returns_error(self, mock_post):
        from lib import http as http_mod
        mock_post.side_effect = http_mod.HTTPError("Too Many Requests", status_code=429)
        result = search_x("test", "2026-01-01", "2026-03-01", token="key")
        self.assertEqual(result["items"], [])
        self.assertIn("rate limited", result.get("error", "").lower())

    @patch("lib.apify_x.http.post")
    def test_empty_list(self, mock_post):
        mock_post.return_value = []
        result = search_x("obscure topic", "2026-01-01", "2026-03-01", token="key")
        self.assertEqual(result["items"], [])
        self.assertNotIn("error", result)

    @patch("lib.apify_x.http.post")
    def test_dedupe_by_tweet_id(self, mock_post):
        tweet = {
            "id_str": "same-id",
            "full_text": "dup across queries",
            "user": {"screen_name": "a"},
        }
        mock_post.return_value = [tweet]
        result = search_x("dup", "2026-01-01", "2026-03-01", depth="deep", token="key")
        ids = [item.get("id") for item in result["items"]]
        self.assertEqual(len(ids), len(set(ids)))


class TestDepthConfig(unittest.TestCase):
    def test_all_depths_have_limit_and_queries(self):
        for depth_name, cfg in DEPTH_CONFIG.items():
            self.assertIn("limit", cfg, f"{depth_name} missing 'limit'")
            self.assertIn("queries", cfg, f"{depth_name} missing 'queries'")

    def test_deep_has_highest_limit(self):
        self.assertGreater(DEPTH_CONFIG["deep"]["limit"], DEPTH_CONFIG["default"]["limit"])
        self.assertGreater(DEPTH_CONFIG["default"]["limit"], DEPTH_CONFIG["quick"]["limit"])

    def test_deep_has_most_queries(self):
        self.assertGreater(DEPTH_CONFIG["deep"]["queries"], DEPTH_CONFIG["quick"]["queries"])


class TestIsOwn(unittest.TestCase):
    def test_own_tweet_detected(self):
        from lib.apify_x import _is_own
        self.assertTrue(_is_own("https://x.com/elonmusk/status/123", "elonmusk"))
        self.assertTrue(_is_own("https://twitter.com/elonmusk/status/123", "@elonmusk"))

    def test_other_author_not_own(self):
        from lib.apify_x import _is_own
        self.assertFalse(_is_own("https://x.com/someoneelse/status/123", "elonmusk"))

    def test_empty_handle_or_url(self):
        from lib.apify_x import _is_own
        self.assertFalse(_is_own("", "elonmusk"))
        self.assertFalse(_is_own("https://x.com/a/status/1", ""))


class TestFromLane(unittest.TestCase):
    def _resp(self, username, tid="1"):
        return [{
            "id_str": tid, "full_text": "anything",
            "created_at": "Tue Jun 15 12:00:00 +0000 2026",
            "favorite_count": 10, "user": {"screen_name": username},
        }]

    def test_from_query_shape_and_no_topic_anded(self):
        from lib import apify_x
        with patch("lib.apify_x.http.post", return_value=self._resp("elonmusk")) as m:
            items = apify_x.search_handles(["@elonmusk"], "Grok 4", "2026-05-19", "2026-06-18",
                                           count_per=8, token="k")
        body = m.call_args[0][1]
        self.assertIn("from:elonmusk", body["searchTerms"])
        # The topic must NOT be AND'd into the from query (by-lane regression).
        self.assertNotIn("Grok 4", " ".join(body["searchTerms"]))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "APF1")

    def test_empty_handles_or_token_returns_empty(self):
        from lib import apify_x
        self.assertEqual(apify_x.search_handles([], "t", "2026-05-19", "2026-06-18", token="k"), [])
        self.assertEqual(apify_x.search_handles(["@x"], "t", "2026-05-19", "2026-06-18", token=""), [])


class TestAboutLane(unittest.TestCase):
    def test_mentions_drop_own_tweets(self):
        from lib import apify_x
        # One actor run returns a mix: the subject's own tweet plus a
        # third-party mention; the own tweet must be filtered out.
        mixed = [
            {
                "id_str": "1", "full_text": "self mention @elonmusk",
                "url": "https://x.com/elonmusk/status/1",
                "user": {"screen_name": "elonmusk"},
            },
            {
                "id_str": "2", "full_text": "talking about @elonmusk",
                "url": "https://x.com/reporter/status/2",
                "user": {"screen_name": "reporter"},
            },
        ]
        with patch("lib.apify_x.http.post", return_value=mixed) as m:
            items = apify_x.search_mentions(["@elonmusk"], "2026-05-19", "2026-06-18",
                                            topic="Elon", count_per=5, token="k")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["author_handle"], "reporter")
        self.assertIn("@elonmusk", m.call_args_list[0][0][1]["searchTerms"][0])


class TestParseResponse(unittest.TestCase):
    def test_parse_returns_items(self):
        result = {"items": [{"id": "AP1"}]}
        self.assertEqual(parse_apify_response(result), [{"id": "AP1"}])

    def test_parse_missing_items(self):
        self.assertEqual(parse_apify_response({}), [])


if __name__ == "__main__":
    unittest.main()
