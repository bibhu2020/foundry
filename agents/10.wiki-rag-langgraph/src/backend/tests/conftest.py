"""Tests use no Azure services: these made-up settings win over the real ones in .env."""

import os

os.environ["FOUNDRY_PROJECT_ENDPOINT"] = "https://test.invalid"
os.environ["FOUNDRY_CHAT_MODEL_DEPLOYMENT"] = "test"
os.environ["FOUNDRY_JUDGE_MODEL_DEPLOYMENT"] = "test"
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_AI_EMBEDDING_DEPLOYMENT"] = "test"
os.environ["AZURE_SEARCH_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_COSMOS_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_COSMOS_DATABASE"] = "test"
