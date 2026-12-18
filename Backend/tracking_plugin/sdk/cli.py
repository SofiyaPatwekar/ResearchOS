import argparse
import json
import os
from pathlib import Path
from typing import Dict

import httpx

_CONFIG_PATH = Path.home() / ".researchos" / "config.json"


def load_saved_config() -> Dict[str, str]:
    if not _CONFIG_PATH.exists():
        return {}
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(api_url: str, token: str):
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump({"api_url": api_url, "token": token}, f, indent=2)


def main():
    parser = argparse.ArgumentParser(prog="researchos", description="ResearchOS Tracking SDK CLI")
    sub = parser.add_subparsers(dest="command")

    login_p = sub.add_parser("login", help="Save API URL and SDK token locally")
    login_p.add_argument("--token", required=True, help="SDK token (ros_live_...)")
    login_p.add_argument("--api-url", default="http://localhost:8000", help="ResearchOS backend URL")

    sub.add_parser("status", help="Show active local SDK configuration and offline queue count")
    sub.add_parser("flush", help="Flush confirmed offline tracking batches to backend")
    sub.add_parser("doctor", help="Verify backend connectivity and SDK authentication")

    args = parser.parse_args()
    cfg = load_saved_config()
    api_url = os.getenv("RESEARCHOS_API_URL") or cfg.get("api_url") or "http://localhost:8000"
    token = os.getenv("RESEARCHOS_TOKEN") or cfg.get("token") or ""

    if args.command == "login":
        save_config(args.api_url, args.token)
        print(f"Saved ResearchOS credentials to {_CONFIG_PATH}")
        return

    if args.command == "flush":
        from .consent import flush_pending_batches

        res = flush_pending_batches(api_url=api_url, token=token)
        print(json.dumps(res, indent=2))
        return

    if args.command == "doctor":
        if not token:
            print("No SDK token configured. Run: researchos login --token <ros_live_...>")
            return
        try:
            with httpx.Client(timeout=10.0) as client:
                r = client.get(f"{api_url.rstrip('/')}/api/me", headers={"Authorization": f"Bearer {token}"})
                print(f"Backend {api_url} -> HTTP {r.status_code}: {r.text}")
        except Exception as exc:
            print(f"Connection failed: {exc}")
        return

    queue_dir = Path.home() / ".researchos" / "queue"
    queued = len(list(queue_dir.glob("*.json"))) if queue_dir.exists() else 0
    print(json.dumps({
        "api_url": api_url,
        "token_configured": bool(token),
        "token_prefix": token[:16] + "..." if token else "",
        "queued_offline_batches": queued,
    }, indent=2))


if __name__ == "__main__":
    main()
