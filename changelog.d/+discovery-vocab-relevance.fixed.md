Refined discovery relevance for broad domains: domain-vocabulary signal, not
momentum-first re-sorting.

Discovery sweeps over a broad domain (e.g. `--discover AI`) were annotating
streams with literal-token relevance, which gave model-launch titles that never
say "ai" ("Qwen 3.8 27B", "Hugging Face", "GLM-5.3") a ~0 relevance and buried
them under upstream's local_rank_score ordering. `annotate_stream` now accepts a
`relevance_vocab`: AI-anchored domains score items as relevant when they touch
the AI vocabulary (binary signal), so upstream's ordering formula is preserved
and the relevance value is meaningful everywhere it is used downstream. The
temporary momentum-first re-sort is removed; the per-source-normalized
nomination ranking (see #discovery-source-normalization) surfaces substantive
stories across feeds.
