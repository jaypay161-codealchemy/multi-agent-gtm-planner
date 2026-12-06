"""Environment and runtime configuration for CrewAI Scope 2 GTM planner."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


def _find_repo_root() -> Path:
    """Resolve the Capstone repository root from this package location."""
    here = Path(__file__).resolve()
    # crewai_gtm/src/crewai_gtm/config.py -> repo root is 4 levels up
    candidate = here.parents[3]
    if (candidate / "mcp_server").exists() or (candidate / "n8n").exists():
        return candidate
    return here.parents[2]


REPO_ROOT = _find_repo_root()
PROJECT_DIR = REPO_ROOT / "crewai_gtm"

# Scope 1 verified baseline metrics for side-by-side telemetry comparison
SCOPE1_BASELINE_LATENCY_MINUTES = 1.58
SCOPE1_BASELINE_COST_USD = 0.006354


def _normalize_mcp_base_url(raw_url: str) -> str:
    """Normalize MCP URL for host execution (strip /sse and map Docker hostname to localhost)."""
    url = (raw_url or "http://localhost:8000").strip().rstrip("/")
    if url.endswith("/sse"):
        url = url[:-4].rstrip("/")
    running_in_docker = Path("/.dockerenv").exists()
    if not running_in_docker and "://mcp_server:" in url:
        url = url.replace("://mcp_server:", "://localhost:")
    return url


def _parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    """Runtime settings loaded from root `.env` and `crewai_gtm/.env`."""

    repo_root: Path = field(default_factory=lambda: REPO_ROOT)
    project_dir: Path = field(default_factory=lambda: PROJECT_DIR)
    outputs_dir: Path = field(default_factory=lambda: PROJECT_DIR / "outputs")
    cache_dir: Path = field(default_factory=lambda: PROJECT_DIR / "cache")

    # LLM & Budget settings
    llm_model: str = "openai/gpt-4.1-mini"
    openrouter_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    max_tokens_per_call: int = 2048
    budget_cap_usd: float = 1.00
    # Blended USD per 1M tokens matching Scope 1 telemetry estimator ($0.60 / 1M tokens)
    cost_per_million_tokens_usd: float = 0.60

    # MCP & SerpAPI settings
    mcp_base_url: str = "http://localhost:8000"
    mcp_sse_url: str = "http://localhost:8000/sse"
    mcp_mock_mode: bool = False
    serpapi_api_key: str = ""
    serpapi_fallback_keys: list[str] = field(default_factory=list)

    # Google Docs & Drive settings
    google_client_secret_path: Path | None = None
    google_token_path: Path = field(default_factory=lambda: PROJECT_DIR / "cache" / "google_token.json")
    google_oauth_port: int = 8085
    google_drive_folder_id: str = ""
    google_docs_template_id: str = ""

    # Logging & Retries
    log_level: str = "INFO"
    max_retries: int = 3
    retry_base_delay_seconds: float = 1.5

    @classmethod
    def from_env(cls, env_path: Path | None = None) -> Settings:
        """Load settings from `.env` files and current process environment."""
        if env_path is not None and env_path.exists():
            load_dotenv(env_path, override=False)
        else:
            local_env = PROJECT_DIR / ".env"
            root_env = REPO_ROOT / ".env"
            if local_env.exists():
                load_dotenv(local_env, override=False)
            if root_env.exists():
                load_dotenv(root_env, override=False)

        raw_mcp = os.getenv("CREWAI_MCP_SERVER_URL") or os.getenv(
            "MCP_SERVER_URL", "http://localhost:8000"
        )
        mcp_base_url = _normalize_mcp_base_url(raw_mcp)
        mcp_sse_url = f"{mcp_base_url}/sse"

        fallback_raw = os.getenv("SERPAPI_FALLBACK_KEYS", "")
        fallback_keys = [k.strip() for k in fallback_raw.split(",") if k.strip()]

        secret_env = os.getenv("GOOGLE_CLIENT_SECRET_PATH", "").strip()
        secret_path: Path | None = None
        if secret_env:
            secret_path = Path(secret_env)
        else:
            for candidate in (
                REPO_ROOT / ".client_secret.json",
                REPO_ROOT / "client_secret.json",
                PROJECT_DIR / ".client_secret.json",
                PROJECT_DIR / "client_secret.json",
            ):
                if candidate.exists():
                    secret_path = candidate
                    break

        outputs_dir = Path(os.getenv("CREWAI_OUTPUTS_DIR", str(PROJECT_DIR / "outputs")))
        cache_dir = Path(os.getenv("CREWAI_CACHE_DIR", str(PROJECT_DIR / "cache")))
        token_path = Path(
            os.getenv("GOOGLE_TOKEN_PATH", str(cache_dir / "google_token.json"))
        )

        def _clean_secret(name: str) -> str:
            val = os.getenv(name, "").strip()
            return "" if val.startswith("replace-with") else val

        return cls(
            outputs_dir=outputs_dir,
            cache_dir=cache_dir,
            llm_model=os.getenv("CREWAI_LLM_MODEL") or os.getenv("LLM_MODEL", "openai/gpt-4.1-mini"),
            openrouter_api_key=_clean_secret("OPENROUTER_API_KEY"),
            openai_api_key=_clean_secret("OPENAI_API_KEY"),
            gemini_api_key=_clean_secret("GEMINI_API_KEY"),
            anthropic_api_key=_clean_secret("ANTHROPIC_API_KEY"),
            max_tokens_per_call=int(os.getenv("MAX_TOKENS_PER_CALL", "2048")),
            budget_cap_usd=float(os.getenv("BUDGET_CAP_USD", "1.00")),
            cost_per_million_tokens_usd=float(os.getenv("COST_PER_MILLION_TOKENS_USD", "0.60")),
            mcp_base_url=mcp_base_url,
            mcp_sse_url=mcp_sse_url,
            mcp_mock_mode=_parse_bool(os.getenv("MCP_MOCK_MODE"), default=False),
            serpapi_api_key=_clean_secret("SERPAPI_API_KEY"),
            serpapi_fallback_keys=fallback_keys,
            google_client_secret_path=secret_path,
            google_token_path=token_path,
            google_oauth_port=int(os.getenv("GOOGLE_OAUTH_PORT", "8085")),
            google_drive_folder_id=os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip(),
            google_docs_template_id=os.getenv("GOOGLE_DOCS_TEMPLATE_ID", "").strip(),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            max_retries=int(os.getenv("CREWAI_MAX_RETRIES", "3")),
            retry_base_delay_seconds=float(os.getenv("CREWAI_RETRY_BASE_DELAY", "1.5")),
        )
