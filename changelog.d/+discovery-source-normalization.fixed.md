Fixed discovery nomination ranking mixing incomparable engagement scales.

The leg-1 nomination pool ranked clusters by raw cross-source engagement, so X
views (millions of impressions) always outranked HN points/comments (thousands)
and the substantive stories of quieter feeds never reached the 15-topic pool -
`--discover` on mixed feeds surfaced only the noisiest source's virality.
`nominate_topic_pool` now normalizes each source's contribution by that
source's max velocity across the pool, so a top story in each source competes
on relative standing. The gate fix in #ai-discovery-gate is what lets HN model
launches into the pool; this is what lets them rank.
