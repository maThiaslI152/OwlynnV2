---
name: weather_lookup
category: general
description: Procedural skill synthesized from user workflow
triggers: [weather_lookup]
version: '1.0'
---
# Weather Lookup
Use the `wttr` tool for current weather, temperature, and conditions in a specific city.
- **Command:** `weather <city>` (e.g., `weather Bangkok`) — fetches from wttr.in via curl_cffi/ddg backend.
- **Fallback:** If no location is specified or the query is complex, fall back to web search for current conditions.