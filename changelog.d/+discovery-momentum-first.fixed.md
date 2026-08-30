Fixed discovery sweeps burying AI-adjacent stories at the pooling stage.

`signals.annotate_stream` sorts stream items by `local_rank_score`
(0.65x relevance, 0.25x freshness, 0.10x engagement). Relevance to the domain
keyword is literal-token based, so a story whose title never says "ai"
("Hugging Face", "Qwen 3.8 27B", "GLM-5.3") scored ~0 relevance, sank to the
bottom of the stream, and `weighted_rrf`'s rank-based pool cut it before the
velocity ranking ever ran - the Hugging Face security incident was invisible to
`--discover AI` even after the listing and gate fixes. Discovery sweeps now
sort each source's stream by engagement (momentum-first) before pooling; the
domain gate already handled relevance, so the pool ranks the notable stories,
not the ones whose titles happen to contain the keyword.
