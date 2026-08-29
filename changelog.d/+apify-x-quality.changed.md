Improved Apify-backed X search quality. The Apify actor ignores a bare `lang`
input field, so language filtering was silently dropping (the correct field is
`tweetLanguage`, now set, plus the `lang:en` search operator is appended to the
query string). Keyword and ABOUT lanes now exclude replies and retweets
(`-filter:replies` / `-filter:retweets`), the search sorts by `Top` instead of
`Latest`, and an engagement floor (`minimumFavorites` / `minimumRetweets`,
depth-based) filters out spam and near-zero-engagement noise. New knobs:
`LAST30DAYS_X_SORT`, `LAST30DAYS_X_MIN_FAVES`, `LAST30DAYS_X_MIN_RETWEETS`,
`LAST30DAYS_X_EXCLUDE_REPLIES`, `LAST30DAYS_X_EXCLUDE_RETWEETS`,
`LAST30DAYS_X_MAX_ITEMS`. The FROM lane keeps the subject's replies (first-party
relationship signals). Also fixed the sync-run wait/timeout to honor the
requested depth instead of the default.
