"""CrewAI multi-agent market research and GTM planning system (Scope 2)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

__version__ = "0.1.0"


def _configure_crewai_runtime_env() -> None:
    """Keep CrewAI telemetry/storage project-local and trust OS TLS certs (Windows/corporate proxies)."""
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:
        pass

    os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")

    project_dir = Path(__file__).resolve().parents[2]
    local_crewai_dir = project_dir / ".crewai"
    local_crewai_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("CREWAI_STORAGE_DIR", str(local_crewai_dir))

    # On Windows, CrewAI's TokenManager reads %LOCALAPPDATA%\crewai\credentials\secret.key on import.
    # If %LOCALAPPDATA%\crewai is not readable/writable (e.g., sandboxed CI), redirect safely.
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA", "")
        probe_dir = Path(local_appdata) / "crewai" / "credentials" if local_appdata else None
        accessible = False
        if probe_dir is not None:
            try:
                probe_dir.mkdir(parents=True, exist_ok=True)
                key_file = probe_dir / "secret.key"
                if key_file.exists():
                    key_file.read_bytes()
                accessible = True
            except OSError:
                accessible = False
        if not accessible:
            fallback_appdata = local_crewai_dir / "appdata"
            fallback_appdata.mkdir(parents=True, exist_ok=True)
            os.environ["LOCALAPPDATA"] = str(fallback_appdata)


_configure_crewai_runtime_env()
