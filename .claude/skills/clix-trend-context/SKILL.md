---
name: clix-trend-context
description: Use when building or running CLIX's context stage: gathering current trends, seasonal events, audience or topic context for clip selection, or preparing context data for a demo video. Uses Firecrawl when connected, otherwise web search.
---

# CLIX trend and context gathering

## Why
CLIX picks clips based on context, not only the transcript: the creator's goal and audience, current trends, and seasonal events (Ramadan, exam season, a big match). This skill gathers that context and saves it in a form the pipeline can read.

## Tools, in order of preference
1. Firecrawl MCP (github.com/firecrawl/firecrawl-mcp-server, MIT) if connected: search, then scrape the best pages to clean Markdown. The hosted service without a key is rate-limited and only offers scrape, search and parse; crawl and agent need a key, which may be paid. Firecrawl can also be self-hosted for free. Warn before anything that needs a paid key.
2. Built-in web search and fetch otherwise.

## Steps
1. Read the job's goal, audience, language and the topic list from S3 (Understanding).
2. Search each main topic plus region and time: recent news, trending discussions, upcoming seasonal events in Egypt and the Arab world.
3. Keep only dated sources; prefer original sources. Default trend window: 30 days.
4. Write JSON into the Shared Timeline:
```json
{
  "context": {
    "collected_at": "ISO date",
    "region": "EG",
    "trends": [{"topic": "", "why_relevant": "", "source_url": "", "source_date": ""}],
    "seasonal_events": [{"name": "", "date_range": "", "source_url": ""}],
    "matched_transcript_topics": [{"topic_id": "", "trend": "", "strength": "low|medium|high"}]
  }
}
```
5. Never invent a trend, date or source. If nothing relevant is found, return empty lists and say so.

## Demo use
Gather context once, save it with the demo job, and reuse it so the demo doesn't depend on live search in the room.

## Limits
Trend matching is a ranking boost, not proof a clip will go viral. Respect each site's terms; scrape only what is needed and cache it.
