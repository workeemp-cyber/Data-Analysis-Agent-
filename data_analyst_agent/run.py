"""
Unified launcher for the RiSE Data Analyst Agent.

Starts:
1. FastAPI Backend (uvicorn) on BACKEND_HOST:BACKEND_PORT
2. Streamlit Frontend on STREAMLIT_PORT (connecting strictly via API_BASE_URL)
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

from app.utils.config import get_settings


def wait_for_backend(url: str, timeout_sec: float = 20.0) -> bool:
    """Poll FastAPI `/health` before launching Streamlit so initial requests never race."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            resp = httpx.get(f"{url}/health", timeout=2.0)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def main() -> None:
    """Launch FastAPI backend and Streamlit UI together with graceful Ctrl+C cleanup."""
    settings = get_settings()
    root = Path(__file__).resolve().parent
    env = os.environ.copy()
    env.setdefault("API_BASE_URL", f"http://{settings.backend_host}:{settings.backend_port}")

    backend_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.backend.main:app",
        "--host",
        settings.backend_host,
        "--port",
        str(settings.backend_port),
    ]
    frontend_cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(root / "app" / "frontend" / "streamlit_app.py"),
        "--server.port",
        str(settings.streamlit_port),
        "--server.headless",
        "true",
    ]

    print(f"Starting FastAPI backend at http://{settings.backend_host}:{settings.backend_port} ...")
    backend_proc = subprocess.Popen(backend_cmd, cwd=str(root), env=env)
    frontend_proc: subprocess.Popen[bytes] | None = None

    try:
        if not wait_for_backend(f"http://127.0.0.1:{settings.backend_port}"):
            print("Warning: Backend took longer than expected to respond; launching UI anyway.")

        print(f"Starting Streamlit UI at http://127.0.0.1:{settings.streamlit_port} ...")
        frontend_proc = subprocess.Popen(frontend_cmd, cwd=str(root), env=env)

        while backend_proc.poll() is None and frontend_proc.poll() is None:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nShutting down services...")
    finally:
        for proc in (frontend_proc, backend_proc):
            if proc is not None and proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGTERM)
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()


if __name__ == "__main__":
    main()
