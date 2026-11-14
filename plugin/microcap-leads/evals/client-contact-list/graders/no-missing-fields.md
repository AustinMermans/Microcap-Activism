---
type: regex
pattern: '"(url|quote|text|ticker|company|market_cap_usd|market_cap_source|market_cap_asof|site|author|post_date)": (null|"")'
match: not_contains
target:
  source: file
  path: leads.json
weight: 2
---
