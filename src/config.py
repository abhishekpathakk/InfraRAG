"""InfraRAG configuration, read from environment variables or a local .env file."""

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    PROJECT_NAME: str = "InfraRAG"
    APP_ENV: str = "development"
    AWS_REGION: str = "ap-south-1"
    AWS_FALLBACK_REGION: str = "us-east-1"
    S3_BUCKET_NAME: str = "infrarag-storage-runbooks"

    # Providers. The defaults run fully offline at no cost.
    USE_MOCK_BEDROCK: bool = True
    EMBEDDING_PROVIDER: str = "local"
    EMBEDDING_DIMENSION: int = 384
    BEDROCK_EMBEDDING_MODEL_ID: str = "amazon.titan-embed-text-v2:0"
    BEDROCK_LLM_MODEL_ID: str = "amazon.nova-micro-v1:0"

    # Optional: a hosted model picks which of the found passages to quote, or refuses. Questions then leave
    # this machine. "none" keeps the pipeline offline, even if a key is present.
    PASSAGE_CHOOSER: Literal["none", "gemini"] = "none"
    GEMINI_API_KEY: str = Field(default="", repr=False)
    GEMINI_MODEL_ID: str = "gemini-3.5-flash-lite"
    GEMINI_BACKUP_MODEL_ID: str = "gemini-3.1-flash-lite"  # has its own free quota; empty turns it off
    CHOOSER_CANDIDATES: int = 25  # the reranker scores only the first RERANK_CANDIDATES of them
    # A question whose best passage scores below this is off-topic, such as a cake recipe, and is not sent to the model.
    # Keep it low: symptoms in everyday words score as low as 0.0002 although a runbook answers them
    CHOOSER_FLOOR: float = 0.0001
    CHOOSER_TIMEOUT_SECONDS: float = 10.0  # 169 of 174 test questions were faster; the API allows 30 in all
    # After a refusal the hosted model rewords the question, and the search runs once more. It starts only this soon
    # after the question arrived, and gets only this long, so that the refusal still arrives in time
    SECOND_SEARCH_START_SECONDS: float = 12.0
    SECOND_SEARCH_SECONDS: float = 12.0

    # Chunk sizes are in embedding-model tokens; BGE-small truncates at 512
    CHUNK_SIZE: int = 400
    CHUNK_OVERLAP: int = 60
    TOP_K: int = 5

    # Refusal. With the reranker on, RERANK_THRESHOLD decides. Otherwise the cosine threshold does.
    MIN_RELEVANCE_THRESHOLD: float = 0.25
    RERANKER_ENABLED: bool = True
    RERANKER_MODEL_ID: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    RERANKER_ONNX_SHA256: str = "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870"
    RERANK_CANDIDATES: int = 10
    RERANKER_THREADS: int | None = None  # None lets ONNX Runtime decide. Set 1 below one vCPU (Lambda)
    RERANK_THRESHOLD: float = 0.7  # chosen on seen data only, see docs/RAG_BENCHMARK.md
    # A question using a word the runbooks never use must reach this to be answered at all, unless a
    # hosted model chooses. Chosen on bench_dev.json.
    UNKNOWN_WORD_THRESHOLD: float = 0.95
    RELATED_THRESHOLD: float = 0.05  # refusals point to passages above this. Below it the hosted model must call its answer complete

    BASE_DIR: Path = ROOT_DIR
    DATA_DIR: Path = ROOT_DIR / "data"
    CACHE_DIR: Path = ROOT_DIR / "index_cache"

    # USD per 1,000 tokens
    BEDROCK_PRICING: dict[str, dict[str, float]] = {
        "amazon.titan-embed-text-v2:0": {"input_per_1k": 0.00002, "output_per_1k": 0.0},
        "amazon.nova-micro-v1:0": {"input_per_1k": 0.000035, "output_per_1k": 0.00014},
        "anthropic.claude-3-haiku-20240307-v1:0": {"input_per_1k": 0.00025, "output_per_1k": 0.00125},
    }

    @model_validator(mode="after")
    def _check_titan_dimension(self) -> "Settings":
        """Titan Text Embeddings V2 has no 384-dimension output, which is the local default."""
        if self.EMBEDDING_PROVIDER == "bedrock" and not self.USE_MOCK_BEDROCK:
            if "EMBEDDING_DIMENSION" not in self.model_fields_set:
                self.EMBEDDING_DIMENSION = 1024
            elif self.EMBEDDING_DIMENSION not in (256, 512, 1024):
                raise ValueError(f"EMBEDDING_DIMENSION must be 256, 512 or 1024 for Titan, got {self.EMBEDDING_DIMENSION}")
        return self


settings = Settings()
