Fixed the discovery keyword gate dropping the biggest AI stories.

The "AI" domain gate required the literal word `ai` in a title, so model-launch
and AI-infrastructure stories that never say "ai" ("Qwen 3.8 27B", "GLM-5.3",
"DeepSeek V4 Pro", "Muse Glimmer", "Nvidia acquires Hugging Face") were filtered
out of `--discover AI` sweeps - leaving only X virality to be nominated. When
the domain resolves to AI (anchors: `ai`/`artificial`/`intelligence`/`machine`),
the gate now matches against a recall-heavy AI vocabulary (model names, labs,
agent/compute/generative terms) instead of literal tokens. Kept in sync across
`pipeline._matches_discovery_domain` and the `reddit_listing` parity copy.
