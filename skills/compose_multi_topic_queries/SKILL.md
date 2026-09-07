---
name: compose_multi_topic_queries
category: research
description: Procedural skill synthesized from user workflow
triggers: [compose_multi_topic_queries]
version: '1.0'
---
# Multi-Topic Query Composition
When a user combines multiple distinct questions into one prompt (e.g., "what is the capital and GDP of Thailand?"), do not concatenate them into a single search query like `"capital city of X — what is its GDP roughly?"`. This muddies results.

**Instead:** Decompose into separate tool calls or sequential searches:
- For simple pairs: run two targeted queries (`search(query="capital of Thailand")`, then `search(query="GDP of Thailand")`).
- For complex multi-part requests: parse the user's intent and generate one search per distinct entity/topic.\n
**Why:** Each query gets a clean result set focused on that topic, rather than a hybrid result set where the second answer is buried or mangled by the first.