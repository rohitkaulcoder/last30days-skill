Fixed HN discovery listing cutting high-scored stories from earlier in the window.

`fetch_discovery_listings` fetched only the current front page + the top-N
(20/40/60 by depth) stories of the window, so a major story that left the front
page mid-window (e.g. the Hugging Face intrusion, 627 pts; the OpenAI-vs-HF
attack timeline, 434 pts) fell below the points cutoff and never reached the
domain gate. The window query now fetches the full top-1000 (Algolia's cap) by
points, so every notable story in the range is available for discovery.
