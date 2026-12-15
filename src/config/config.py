"""Provider catalogs and runtime settings. Keys come from the UI or the environment."""

import os

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

load_dotenv()

MODELS = {
    "ollama": {
        "llm": [
            "gemma4:e4b",
            "qwen2:1.5b",
            "smollm:1.7b",
            "deepseek-coder:1.3b",
            "llava:latest",
        ],
        "embedding": ["qwen3-embedding:latest"],
        "base_url": "http://localhost:11434",
    },
    "openai": {
        "llm": [
            "gpt-4o-mini",
            "gpt-4o",
            "gpt-4.1-mini",
        ],
        "embedding": [
            "text-embedding-3-small",
            "text-embedding-3-large",
        ],
    },
}


class Config:
    def __init__(self,provider: str,llm_model: str = "",embedding_model: str = "",api_key: str = "",base_url: str = "",) -> None:
        self.provider = (provider or "").strip().lower()
        catalog = MODELS.get(self.provider)
        if catalog is None:
            raise ValueError(
                f"Provider {self.provider!r} is not supported. "
                f"Choose one of: {', '.join(MODELS)}"
            )

        self.llm_model = self._pick(llm_model, catalog["llm"], "LLM")
        self.embedding_model = self._pick(embedding_model, catalog["embedding"], "embedding")
        self.api_key = api_key or os.getenv("OPENAI_API_KEY", "")
        self.base_url = (base_url or "").strip() or catalog.get("base_url", "")

    @staticmethod
    def _pick(value: str, options: list[str], kind: str) -> str:
        name = (value or "").strip()
        if not name:
            return options[0]
        if name not in options:
            raise ValueError(
                f"{kind} model {name!r} is not configured. Choose one of: {', '.join(options)}"
            )
        return name

    def get_llm(self):
        if self.provider == "openai":
            if not self.api_key:
                raise ValueError("OpenAI API key is required.")
            return init_chat_model(
                self.llm_model,
                model_provider="openai",
                api_key=self.api_key,
            )
        return init_chat_model(
            self.llm_model,
            model_provider="ollama",
            base_url=self.base_url,
        )
