"""InfraRAG configuration, read from environment variables or a local .env file."""

from pathlib import Path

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

    # Chunk sizes are in embedding-model tokens; BGE-small truncates at 512
    CHUNK_SIZE: int = 400
    CHUNK_OVERLAP: int = 60
    TOP_K: int = 3

    # Refusal. With the reranker on, RERANK_THRESHOLD decides. Otherwise the cosine threshold does.
    MIN_RELEVANCE_THRESHOLD: float = 0.25
    RERANKER_ENABLED: bool = True
    RERANKER_MODEL_ID: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    RERANKER_ONNX_SHA256: str = "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870"
    RERANK_CANDIDATES: int = 10
    RERANK_THRESHOLD: float = 0.7  # chosen on seen data only, see docs/RAG_BENCHMARK.md

    BASE_DIR: Path = ROOT_DIR
    DATA_DIR: Path = ROOT_DIR / "data"
    CACHE_DIR: Path = ROOT_DIR / "index_cache"

    # USD per 1,000 tokens
    BEDROCK_PRICING: dict[str, dict[str, float]] = {
        "amazon.titan-embed-text-v2:0": {"input_per_1k": 0.00002, "output_per_1k": 0.0},
        "amazon.nova-micro-v1:0": {"input_per_1k": 0.000035, "output_per_1k": 0.00014},
        "anthropic.claude-3-haiku-20240307-v1:0": {"input_per_1k": 0.00025, "output_per_1k": 0.00125},
    }


settings = Settings()
