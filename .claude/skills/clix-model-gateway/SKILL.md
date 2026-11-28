---
name: clix-model-gateway
description: Use when setting up or changing which LLMs CLIX calls, adding fallback between free providers, hitting rate limits or quota errors, or using OmniRoute as the CLIX model gateway.
---

# CLIX model gateway (OmniRoute)

## Why
The CLIX system overview has a "Model gateway" service: one API for all models. OmniRoute (MIT, github.com/cheaper-inference/OmniRoute) is a free local gateway with one OpenAI-compatible endpoint that routes to many providers and falls back automatically when a free quota runs out.

## Setup outline
1. Install OmniRoute following its README (npm package, Docker or desktop build). Check the README for current steps; do not guess them.
2. Connect the free providers the team already has keys for (Groq first). Create an OmniRoute key.
3. Its default local endpoint per the README is `http://localhost:20128/v1`. Confirm on the machine.
4. Point CLIX at it in `app/graph/llm.py` using `langchain-openai`:
```python
import os
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()

def make_llm(model: str):
    return ChatOpenAI(
        base_url=os.getenv("OMNIROUTE_URL", "http://localhost:20128/v1"),
        api_key=os.getenv("OMNIROUTE_KEY"),
        model=model,
    )
```
Keep the direct Groq client as a fallback switch through an env variable, so the project still runs if OmniRoute is down.

## Rules for CLIX
- Transcription stays direct to Groq Whisper unless OmniRoute is confirmed to support the audio transcription endpoint.
- Use different models for S4 (clip builder) and S5 (evaluator) so the evaluator is independent.
- Pin models for the demo and evaluation runs; `auto` routing can switch models between runs and make results impossible to compare.
- Log the provider and model that answered each call into the Shared Timeline.
- Each free provider sets its own limits and terms. Skip providers OmniRoute marks to avoid, and tell the team if a provider's terms forbid this use.
- Never put keys in code; use `.env`, which stays in `.gitignore`.
