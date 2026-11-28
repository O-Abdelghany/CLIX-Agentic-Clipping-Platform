"""Tests never read the real .env file, so they never use a real API key."""

import app.llm

app.llm.ENV_FILE = None
