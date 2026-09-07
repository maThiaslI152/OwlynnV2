---
name: reprompt_on_no_tools
category: productivity
description: Procedural skill synthesized from user workflow
triggers: [reprompt_on_no_tools]
version: '1.0'
---
### Re-route on no-tools path
When a tool call is needed but the model ran without tools, don't retry blindly — rephrase with an explicit action verb: 'search the web for...', 'run python to calculate', or 'check my files'. The user was told exactly what phrasing worked.