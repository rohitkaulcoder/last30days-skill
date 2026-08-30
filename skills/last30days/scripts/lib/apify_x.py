"""Apify X search source for the v3.0.0 last30days pipeline.

Uses the Apify REST API to run the apidojo/tweet-scraper actor
synchronously and read back tweets with engagement metrics. Requires an
APIFY_API_TOKEN from console.apify.com (usage-based billing).

The actor runs on Apify's infrastructure, so no X browser session or X
credential is ever read locally; the token only authenticates to Apify.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import http, log
from .relevance import token_overlap_relevance as _compute_relevance

# Per-process probe cache: (state, reason). state is "unset" until probed,
# then True (working) | False (auth/payment failure) | None (inconclusive).
_probe_cache: tuple = ("unset", "")

# Depth configurations: number of results to request per query
DEPTH_CONFIG = {
    "quick": {"limit": 15, "queries": 1},
    "default": {"limit": 30, "queries": 2},
    "deep": {"limit": 60, "queries": 3},
}

# apidojo/tweet-scraper is the most widely used X scraping actor on Apify.
# Synchronous run endpoint: run the actor, wait, and stream the dataset items
# straight back — no run-id polling needed.
_ACTOR_ID = "apidojo/tweet-scraper"
_ACTOR_PATH_ID = "apidojo~tweet-scraper"  # URL-safe form of the actor id
_SYNC_RUN_URL = f"https://api.apify.com/v2/acts/{_ACTOR_PATH_ID}/run-sync-get-dataset-items"

# Wall-clock caps for a single sync run. tweet-scraper is a heavy actor; the
# sync endpoint waits for the run to finish, so the HTTP timeout must exceed
# the run itself. Query-timeout maps depth -> (run wait cap, http timeout).
_RUN_WAIT = {
    "quick": 90,
    "default": 180,
    "deep": 300,
}
_HTTP_TIMEOUT = {depth: wait + 30 for depth, wait in _RUN_WAIT.items()}


def _log(msg: str):
    log.source_log("Apify", msg, tty_only=False)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _search_quality(depth: str) -> Dict[str, Any]:
    """X search quality knobs for the Apify actor.

    The apidojo/tweet-scraper actor ignores a bare ``lang`` input - language
    filtering only works through the ``tweetLanguage`` field and the ``lang:en``
    search operator. ``sort`` defaults to Top (the actor docs recommend it for
    result quality over Latest), and ``minimumFavorites`` / ``minimumRetweets``
    gate out spam and near-zero-engagement noise. Reply/retweet exclusion rides
    on the Twitter search operators ``-filter:replies`` / ``-filter:retweets``.

    All knobs are overridable via LAST30DAYS_X_* env vars (exported into
    os.environ by env.py when set in .env).
    """
    sort = (os.environ.get("LAST30DAYS_X_SORT") or "Top").strip().title()
    if sort not in ("Top", "Latest", "Latest + Top"):
        sort = "Top"
    return {
        "sort": sort,
        "min_faves": _env_int(
            "LAST30DAYS_X_MIN_FAVES",
            {"quick": 0, "default": 5, "deep": 10}.get(depth, 5),
        ),
        "min_retweets": _env_int("LAST30DAYS_X_MIN_RETWEETS", 0),
        "exclude_replies": _env_bool("LAST30DAYS_X_EXCLUDE_REPLIES", True),
        "exclude_retweets": _env_bool("LAST30DAYS_X_EXCLUDE_RETWEETS", True),
        "max_items": _env_int("LAST30DAYS_X_MAX_ITEMS", 0),
    }


def _extract_core_subject(topic: str) -> str:
    """Extract core subject for X search queries."""
    from .query import extract_core_subject
    return extract_core_subject(topic, max_words=5, strip_suffixes=True)


def expand_apify_queries(topic: str, depth: str) -> List[str]:
    """Generate query variants based on depth.

    Mirrors xquik's expansion so Apify covers the same query space (core
    subject, full topic, compound terms) for parity across key-based backends.

    Args:
        topic: Research topic
        depth: "quick", "default", or "deep"

    Returns:
        List of query strings (1 for quick, 2 for default, 3 for deep).
    """
    core = _extract_core_subject(topic)
    # Anti-bare-generic guard (#607): never let the core collapse to a single
    # bare token when the topic carries more — a lone generic word floods X with
    # off-topic collisions. Fall back to the full multi-word topic as the anchor.
    topic_clean = topic.strip()
    if len(core.split()) <= 1 and len(topic_clean.split()) > 1 and core.lower() != topic_clean.lower():
        core = topic_clean
    queries = [core]

    # Add original topic if meaningfully different
    if topic.lower().strip() != core.lower().strip():
        queries.append(topic.strip())

    # Add compound term variant for deep searches
    if len(queries) < 3:
        from .query import extract_compound_terms
        compounds = extract_compound_terms(topic)
        if compounds:
            or_parts = " OR ".join(f'"{t}"' for t in compounds[:3])
            queries.append(f"({or_parts})")

    cap = DEPTH_CONFIG.get(depth, DEPTH_CONFIG["default"])["queries"]
    return queries[:cap]


def search_x(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str = "",
) -> Dict[str, Any]:
    """Search X via the Apify tweet-scraper actor.

    Args:
        topic: Search topic
        from_date: Start date (YYYY-MM-DD)
        to_date: End date (YYYY-MM-DD)
        depth: Research depth - "quick", "default", or "deep"
        token: Apify API token

    Returns:
        Dict with "items" list and optional "error" string.
    """
    if not token:
        return {"items": [], "error": "No APIFY_API_TOKEN configured"}

    cfg = DEPTH_CONFIG.get(depth, DEPTH_CONFIG["default"])
    queries = expand_apify_queries(topic, depth)
    all_items: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    for query_text in queries:
        items, auth_error = _execute_search(
            query_text, cfg["limit"], from_date, to_date, token,
            label=query_text, id_prefix="AP",
            seen_ids=seen_ids, relevance_query=query_text,
            index_offset=len(all_items), depth=depth,
        )
        if auth_error:
            # Auth/payment failure is fatal for the whole source — return it so
            # the caller settles honestly instead of silently empty.
            return {"items": [], "error": auth_error}
        all_items.extend(items)

    return {"items": all_items}


def _execute_search(
    q: str,
    limit: int,
    from_date: str,
    to_date: str,
    token: str,
    *,
    label: str,
    id_prefix: str,
    seen_ids: set[str],
    relevance_query: str,
    index_offset: int = 0,
    depth: str = "default",
    exclude_replies: bool = True,
    exclude_retweets: bool = True,
) -> tuple[List[Dict[str, Any]], str | None]:
    """Run one Apify sync actor run and parse its tweets.

    Returns ``(items, auth_error)``. ``auth_error`` is a non-empty string only
    on a fatal auth/payment failure (401/403); transient/HTTP errors log and
    return ``([], None)`` so one bad lane never discards another's results.
    ``relevance_query`` (the topic) is what items are scored against — for the
    handle lanes that differs from the search query (``from:handle``).
    ``index_offset`` keeps item ids unique across multiple calls that share an
    accumulator (multi-query topic search, per-handle lanes).

    Search-quality operators (``lang:en``, ``-filter:replies``,
    ``-filter:retweets``) are appended to the query string because the actor
    ignores a bare ``lang`` input field. ``exclude_replies`` is lane-controlled:
    the FROM lane keeps the subject's replies (relationship signals), the
    keyword and ABOUT lanes drop them.
    """
    _log(f"Searching: {label}")
    quality = _search_quality(depth)
    operators = " lang:en"
    if exclude_replies:
        operators += " -filter:replies"
    if exclude_retweets:
        operators += " -filter:retweets"
    actor_input: Dict[str, Any] = {
        "searchTerms": [f"{q}{operators}"],
        "maxItems": quality["max_items"] or limit,
        "start": from_date,
        "end": to_date,
        "sort": quality["sort"],
        "tweetLanguage": "en",
        "includeSearchTerms": False,
    }
    if quality["min_faves"]:
        actor_input["minimumFavorites"] = quality["min_faves"]
    if quality["min_retweets"]:
        actor_input["minimumRetweets"] = quality["min_retweets"]
    params = {
        "timeout": _RUN_WAIT.get(depth, _RUN_WAIT["default"]),
        "token": token,
    }
    try:
        # run-sync-get-dataset-items returns the dataset items array directly
        # as the JSON response body when the run completes within the wait cap.
        response = http.post(
            _SYNC_RUN_URL,
            actor_input,
            params=params,
            timeout=_HTTP_TIMEOUT.get(depth, _HTTP_TIMEOUT["default"]),
            retries=1,
        )
    except http.HTTPError as exc:
        status = getattr(exc, "status_code", None)
        if status in (401, 403):
            return [], f"Apify auth failed ({status})"
        if status == 429:
            return [], "Apify rate limited (429)"
        _log(f"HTTP error for '{label}': {exc}")
        return [], None
    except Exception as exc:
        _log(f"Error for '{label}': {exc}")
        return [], None

    tweets = response if isinstance(response, list) else response.get("items", [])
    if not isinstance(tweets, list):
        return [], None
    items: List[Dict[str, Any]] = []
    for tweet in tweets:
        if not isinstance(tweet, dict):
            continue
        tweet_id = str(tweet.get("id_str", tweet.get("id", "")))
        if tweet_id in seen_ids:
            continue
        seen_ids.add(tweet_id)
        item = _parse_tweet(tweet, index_offset + len(items), relevance_query, id_prefix=id_prefix)
        if item:
            items.append(item)
    return items, None


def _is_own(url: str, handle: str) -> bool:
    """True when a tweet URL is authored by ``handle`` (their own post).

    Used by the ABOUT lane to drop the subject's own tweets so only mentions
    *by others* remain. Handles both x.com and twitter.com permalinks.
    """
    u = (url or "").lower()
    h = handle.lower().lstrip("@").strip()
    return bool(h) and (f"x.com/{h}/status" in u or f"twitter.com/{h}/status" in u)


def search_handles(
    handles: List[str],
    topic: str,
    from_date: str,
    to_date: str,
    *,
    count_per: int = 8,
    token: str = "",
) -> List[Dict[str, Any]]:
    """FROM lane: tweets authored BY each handle (their own timeline).

    The topic is NOT AND'd into the query — we pull the raw timeline and use
    ``topic`` for relevance ranking only. Returns a flat list of item dicts
    (mirrors ``bird_x.search_handles`` / ``xquik.search_handles``).
    """
    if not token or not handles:
        return []
    items: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in handles:
        handle = str(raw).lstrip("@").strip()
        if not handle:
            continue
        q = f"from:{handle}"
        got, auth_error = _execute_search(
            q, count_per, from_date, to_date, token,
            label=f"from:{handle}", id_prefix="APF",
            seen_ids=seen_ids, relevance_query=topic,
            index_offset=len(items),
            exclude_replies=False, exclude_retweets=True,
        )
        if auth_error:
            break  # fatal auth/payment failure — stop, keep what we have
        items.extend(got)
    return items


def search_mentions(
    handles: List[str],
    from_date: str,
    to_date: str,
    *,
    topic: str = "",
    count_per: int = 5,
    token: str = "",
) -> List[Dict[str, Any]]:
    """ABOUT lane: tweets mentioning each handle, authored by OTHERS.

    Queries ``@handle`` then drops the handle's own tweets (``_is_own``) so only
    third-party mentions remain. Returns a flat list of item dicts.
    """
    if not token or not handles:
        return []
    items: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in handles:
        handle = str(raw).lstrip("@").strip()
        if not handle:
            continue
        q = f"@{handle}"
        got, auth_error = _execute_search(
            q, count_per, from_date, to_date, token,
            label=f"@{handle}", id_prefix="APA",
            seen_ids=seen_ids, relevance_query=topic,
            index_offset=len(items),
            exclude_replies=True, exclude_retweets=True,
        )
        if auth_error:
            break
        items.extend(it for it in got if not _is_own(it.get("url", ""), handle))
    return items


def probe_works(token: str, timeout: int = 30) -> Optional[bool]:
    """Cheap runtime check that the Apify token can start the actor.

    Returns True (working), False (a clear auth/payment failure — 401/403), or
    None (inconclusive: timeout / transient HTTP) so callers fail open. The
    human-readable reason is available via ``probe_reason()``. Cached per
    process so repeated diagnose calls don't re-probe.
    """
    global _probe_cache
    if _probe_cache[0] != "unset":
        return _probe_cache[0]
    if not token:
        _probe_cache = (False, "no APIFY_API_TOKEN configured")
        return False
    from datetime import timedelta, timezone
    since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    actor_input: Dict[str, Any] = {
        "searchTerms": ["from:x"],  # the platform's own account posts frequently
        "maxItems": 1,
        "start": since,
        "end": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "sort": "Latest",
    }
    params = {"timeout": min(timeout, 90), "token": token}
    try:
        # retries=1 (a single attempt): retries=0 makes the http layer's
        # `while attempt < effective_retries` loop never run and it raises a
        # generic "no error details" HTTPError, which probe would misread.
        http.post(
            _SYNC_RUN_URL,
            actor_input,
            params=params,
            timeout=timeout + 10,
            retries=1,
        )
    except http.HTTPError as exc:
        status = getattr(exc, "status_code", None)
        if status in (401, 403):
            _probe_cache = (False, f"Apify auth failed ({status})")
        elif status == 429:
            _probe_cache = (False, "Apify rate limited (429)")
        else:
            _probe_cache = (None, f"Apify probe inconclusive ({status})")
        return _probe_cache[0]
    except Exception as exc:
        _probe_cache = (None, f"Apify probe inconclusive ({type(exc).__name__})")
        return None
    _probe_cache = (True, "ok")
    return True


def probe_reason() -> str:
    """Human-readable reason for the last ``probe_works`` result (or '')."""
    return _probe_cache[1]


def search_and_enrich(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    token: str = "",
) -> Dict[str, Any]:
    """Search X via Apify and return results.

    Apify's tweet-scraper returns full engagement data by default, so no
    separate enrichment step is needed.
    """
    return search_x(topic, from_date, to_date, depth=depth, token=token)


def parse_apify_response(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract items from search response.

    Args:
        response: Response dict from search_x()

    Returns:
        List of normalized item dicts.
    """
    return response.get("items", [])


def _parse_tweet(
    tweet: Dict[str, Any], index: int, query: str, id_prefix: str = "AP"
) -> Dict[str, Any] | None:
    """Parse a single tweet from the actor output into the standard item format."""
    author = tweet.get("user") or tweet.get("author") or {}
    # apidojo/tweet-scraper emits "author": {"userName": ...}; accept the
    # "userName" / "screen_name" / "username" spellings across actor versions.
    username = str(author.get("userName") or author.get("screen_name") or author.get("username") or "").lstrip("@")
    tweet_id = str(tweet.get("id_str") or tweet.get("id") or "")

    # Build URL. The actor emits a real x.com permalink in "url"; only fall
    # back to constructing one when that field is absent.
    url = tweet.get("url") or ""
    if not url and username and tweet_id:
        url = f"https://x.com/{username}/status/{tweet_id}"
    if not url:
        return None

    # Parse date
    date = None
    created_at = tweet.get("createdAt") or tweet.get("created_at") or ""
    if created_at:
        try:
            if len(created_at) > 10 and created_at[10] == "T":
                dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            else:
                dt = datetime.strptime(created_at, "%a %b %d %H:%M:%S %z %Y")
            date = dt.strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            pass

    text = str(tweet.get("fullText") or tweet.get("full_text") or tweet.get("text") or "").strip()[:500]

    # Leading-run @mentions = who the post is directed at (reply target). Shared
    # parser with bird/xquik so the first-party interaction signal fires here too.
    from .query import leading_mentions
    mentioned_handles = leading_mentions(text)

    # Build engagement dict with full metrics. _first_present (not `or`)
    # preserves explicit zeros: `0 or fallback` would silently null them.
    engagement = {
        "likes": _safe_int(_first_present(tweet.get("favorite_count"), tweet.get("like_count"), tweet.get("likeCount"))),
        "reposts": _safe_int(_first_present(tweet.get("retweet_count"), tweet.get("retweetCount"))),
        "replies": _safe_int(_first_present(tweet.get("reply_count"), tweet.get("replyCount"))),
        "quotes": _safe_int(_first_present(tweet.get("quote_count"), tweet.get("quoteCount"))),
        "views": _safe_int(_first_present(tweet.get("view_count"), tweet.get("viewCount"))),
        "bookmarks": _safe_int(_first_present(tweet.get("bookmark_count"), tweet.get("bookmarkCount"))),
    }

    return {
        "id": f"{id_prefix}{index + 1}",
        "text": text,
        "url": url,
        "author_handle": username,
        "date": date,
        "engagement": engagement,
        "mentioned_handles": mentioned_handles,
        "relevance": _compute_relevance(query, text) if query else 0.7,
        "why_relevant": "",
    }


def _safe_int(value: Any) -> int | None:
    """Convert value to int, returning None on failure."""
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _first_present(*values: Any) -> Any:
    """First non-None value, preserving explicit zeros (``0`` is a valid metric)."""
    for value in values:
        if value is not None:
            return value
    return None
