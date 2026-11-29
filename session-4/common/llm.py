"""Chat model via OpenRouter (OpenAI-compatible API) - one place to change the model for every demo."""
import os

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()

OPENROUTER_URL = "https://openrouter.ai/api/v1"


def get_llm(temperature: float = 0.0):
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("Set OPENROUTER_API_KEY in .env (see .env.example).")
    return ChatOpenAI(
        model=os.environ.get("MODEL_NAME", "anthropic/claude-sonnet-4.5"),
        base_url=OPENROUTER_URL,
        api_key=key,
        temperature=temperature,
        max_tokens=1500,
    )
