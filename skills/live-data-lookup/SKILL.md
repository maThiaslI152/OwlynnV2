---
name: live-data-lookup
category: research
description: Procedural skill synthesized from user workflow
triggers: [live-data-lookup]
version: '1.0'
---
# Live Data Lookup
For real-time information — weather, current events, recent statistics — use the appropriate tool instead of relying on internal knowledge:
- **Weather:** `curl -s wttr.in/<city>` (e.g., `wttr.in/Bangkok`) for a concise forecast.
- **Current Events / Facts:** Use web search via curl_cffi with a focused query rather than broad searches.