Added an Apify-backed X search backend (`APIFY_API_TOKEN`, runs the
`apidojo/tweet-scraper` actor) to the X backend chain after xquik. Key-based,
usage-billed via Apify; runs on Apify's infrastructure so no X browser session
is read locally. Supports the FROM/ABOUT handle lanes alongside bird/grok/xquik
and reports through doctor/diagnose.
