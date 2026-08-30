Fixed Reddit discovery sweeps returning nothing for broad technology domains.

A domain-level sweep like `--discover AI` resolved no peer subreddits and fell
back to r/all, where the keyless shreddit partial endpoint now serves a
bot-detection challenge (0 cards parsed) and the arctic-shift supplement
skipped `all` entirely - so Reddit contributed zero candidates. Added an
`ai_technology` category (patterns `artificial intelligence`, `machine
learning`, `ai`; declared last so specific product categories still win) whose
peer subs (artificial, MachineLearning, LocalLLaMA, OpenAI, LLMDevs,
singularity, ChatGPT, technology) restore real Reddit signal. `reddit_arctic`
now expands `all` to a broad default-sub proxy instead of skipping it, fetches
larger recency batches (arctic-shift is recency-only, so raw batches are
dominated by seconds-old score-1 posts), and supports a client-side `min_score`
floor; the discovery supplement passes 5 to keep posts with real accumulated
engagement.
