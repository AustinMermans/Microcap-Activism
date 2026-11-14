---
type: regex
pattern: '"sites_with_leads": ([2-9]|[1-9][0-9])\b'
target:
  source: file
  path: run_report.json
weight: 2
---
