import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

_QUEUE_DIR = Path.home() / ".researchos" / "queue"


class ConsentConfig:
    def __init__(
        self,
        upload_dataset_file: bool = False,
        log_metadata: bool = True,
        sync_lineage: bool = True,
        log_version_hashes: bool = True,
    ):
        self.upload_dataset_file = upload_dataset_file
        self.log_metadata = log_metadata
        self.sync_lineage = sync_lineage
        self.log_version_hashes = log_version_hashes

    def to_dict(self) -> Dict[str, bool]:
        return {
            "upload_dataset_file": self.upload_dataset_file,
            "log_metadata": self.log_metadata,
            "sync_lineage": self.sync_lineage,
            "log_version_hashes": self.log_version_hashes,
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "ConsentConfig":
        d = data or {}
        return cls(
            upload_dataset_file=bool(d.get("upload_dataset_file", False)),
            log_metadata=bool(d.get("log_metadata", True)),
            sync_lineage=bool(d.get("sync_lineage", True)),
            log_version_hashes=bool(d.get("log_version_hashes", True)),
        )


def format_session_checklist(
    summary: Dict[str, Any],
    consent: Optional[ConsentConfig] = None,
) -> str:
    """
    Renders the natural breakpoint session checklist for terminal / console display.
    """
    cfg = consent or ConsentConfig()
    ds_list = summary.get("datasets_touched", [])
    exp_list = summary.get("experiments_run", [])
    prep_list = summary.get("preprocessing_steps", [])

    lines = [
        "================================================================",
        "         ResearchOS Tracking SDK - Session Checklist           ",
        "================================================================",
        f" Session ID:    {summary.get('session_id')}",
        f" Datasets:      {len(ds_list)} captured",
        f" Preprocessing: {len(prep_list)} steps captured",
        f" Experiments:   {len(exp_list)} runs recorded",
        "----------------------------------------------------------------",
    ]

    for d in ds_list:
        sha = d.get("sha256", "")
        sha_str = f" [{sha[:8]}]" if sha and cfg.log_version_hashes else ""
        lines.append(
            f"  * [Dataset] {d.get('name')} ({d.get('rows_count')} rows x {d.get('columns_count')} cols){sha_str}"
        )

    for p in prep_list:
        lines.append(f"  * [Prep]    {p.get('step_name')} ({p.get('duration_ms', 0)}ms)")

    for e in exp_list:
        metrics = e.get("metrics") or {}
        metric_parts = [f"{k}={v}" for k, v in list(metrics.items())[:4]]
        metric_str = f" | {', '.join(metric_parts)}" if metric_parts else ""
        lines.append(
            f"  * [Model]   {e.get('model_name')} ({e.get('duration_str')}, N={e.get('sample_size')}){metric_str}"
        )

    mark = lambda flag: "X" if flag else " "
    lines.extend([
        "----------------------------------------------------------------",
        " Privacy & Consent:",
        f"  [{mark(cfg.log_metadata)}] Log experiment metadata & parameters",
        f"  [{mark(cfg.sync_lineage)}] Sync pipeline lineage graph",
        f"  [{mark(cfg.log_version_hashes)}] Log SHA-256 fingerprint hashes",
        f"  [{mark(cfg.upload_dataset_file)}] Upload raw dataset files (explicit consent)",
        "================================================================",
    ])
    return "\n".join(lines)


def prompt_session_consent(
    summary: Dict[str, Any],
    consent: Optional[ConsentConfig] = None,
) -> Optional[ConsentConfig]:
    """
    Interactive natural-breakpoint confirmation prompt.
    Returns confirmed ConsentConfig, or None if the user aborts sync.
    """
    cfg = ConsentConfig.from_dict((consent or ConsentConfig()).to_dict())
    if not sys.stdin or not sys.stdin.isatty():
        return cfg

    while True:
        print("\n" + format_session_checklist(summary, cfg))
        choice = input(
            "Confirm sync? [y=Sync, n=Discard, 1=Toggle dataset upload, 2=Toggle lineage, 3=Toggle hashes]: "
        ).strip().lower()
        if choice in ("y", "yes", ""):
            return cfg
        if choice in ("n", "no", "q", "quit"):
            return None
        if choice == "1":
            cfg.upload_dataset_file = not cfg.upload_dataset_file
        elif choice == "2":
            cfg.sync_lineage = not cfg.sync_lineage
        elif choice == "3":
            cfg.log_version_hashes = not cfg.log_version_hashes


def _sanitize_payload(summary: Dict[str, Any], consent: ConsentConfig) -> Dict[str, Any]:
    datasets = []
    for d in summary.get("datasets_touched", []):
        item = dict(d)
        if not consent.log_version_hashes:
            item.pop("sha256", None)
        if not consent.log_metadata:
            item = {"name": item.get("name"), "sha256": item.get("sha256", "")}
        datasets.append(item)

    experiments = summary.get("experiments_run", []) if consent.log_metadata else []
    preprocessing = summary.get("preprocessing_steps", []) if consent.log_metadata else []

    return {
        "session_id": summary.get("session_id"),
        "project_id": summary.get("project_id") or None,
        "started_at": summary.get("started_at"),
        "consent": consent.to_dict(),
        "environment": summary.get("environment", {}) if consent.log_metadata else {},
        "datasets": datasets,
        "experiments": experiments,
        "preprocessing": preprocessing,
    }


def _enqueue_offline_batch(api_url: str, payload: Dict[str, Any]) -> Path:
    _QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    sid = payload.get("session_id") or "unknown"
    target = _QUEUE_DIR / f"{sid}.json"
    with open(target, "w", encoding="utf-8") as f:
        json.dump({"api_url": api_url, "payload": payload}, f, indent=2)
    return target


def _upload_consented_dataset_files(
    client: httpx.Client,
    api_url: str,
    headers: Dict[str, str],
    summary: Dict[str, Any],
) -> List[Dict[str, Any]]:
    uploaded: List[Dict[str, Any]] = []
    session_id = summary.get("session_id") or ""
    project_id = summary.get("project_id") or ""
    for ds in summary.get("datasets_touched", []):
        raw_path = ds.get("path")
        if not raw_path or str(raw_path).startswith("<"):
            continue
        p = Path(raw_path)
        if not p.exists() or not p.is_file():
            continue
        try:
            with open(p, "rb") as f:
                files = {"file": (p.name, f, "application/octet-stream")}
                data = {
                    "session_id": session_id,
                    "dataset_name": ds.get("name") or p.name,
                    "sha256": ds.get("sha256") or "",
                }
                if project_id:
                    data["project_id"] = project_id
                resp = client.post(
                    f"{api_url.rstrip('/')}/api/tracking/upload-dataset",
                    headers=headers,
                    data=data,
                    files=files,
                )
                if resp.status_code in (200, 201):
                    uploaded.append(resp.json())
        except Exception as exc:
            uploaded.append({"dataset": p.name, "status": "error", "message": str(exc)})
    return uploaded


def sync_batch_to_backend(
    api_url: str,
    token: str,
    summary: Dict[str, Any],
    consent: Optional[ConsentConfig] = None,
    queue_on_failure: bool = True,
) -> Dict[str, Any]:
    """
    Transmits the confirmed tracking batch (and optional consented dataset files)
    to the ResearchOS FastAPI backend. Queues locally on network/5xx errors.
    """
    if consent is None:
        consent = ConsentConfig()

    if not token:
        return {"status": "error", "message": "Missing RESEARCHOS_TOKEN / SDK API key."}

    payload = _sanitize_payload(summary, consent)
    headers = {"Authorization": f"Bearer {token}"}

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{api_url.rstrip('/')}/api/tracking/sync",
                json=payload,
                headers={**headers, "Content-Type": "application/json"},
            )
            if resp.status_code in (200, 201):
                result = resp.json()
                if consent.upload_dataset_file:
                    result["uploaded_files"] = _upload_consented_dataset_files(
                        client, api_url, headers, summary
                    )
                return result
            if resp.status_code >= 500 and queue_on_failure:
                q_path = _enqueue_offline_batch(api_url, payload)
                return {
                    "status": "queued_offline",
                    "code": resp.status_code,
                    "queue_path": str(q_path),
                    "message": resp.text,
                }
            return {
                "status": "error",
                "code": resp.status_code,
                "message": resp.text,
            }
    except Exception as exc:
        if queue_on_failure:
            q_path = _enqueue_offline_batch(api_url, payload)
            return {
                "status": "queued_offline",
                "queue_path": str(q_path),
                "message": str(exc),
            }
        return {"status": "error", "message": str(exc)}


def flush_pending_batches(api_url: Optional[str] = None, token: str = "") -> Dict[str, Any]:
    """Retries any previously confirmed offline tracking batches."""
    if not _QUEUE_DIR.exists():
        return {"flushed": 0, "failed": 0, "remaining": 0}
    if not token:
        return {"status": "error", "message": "Missing auth token"}

    flushed = 0
    failed = 0
    for q_file in sorted(_QUEUE_DIR.glob("*.json")):
        try:
            with open(q_file, "r", encoding="utf-8") as f:
                item = json.load(f)
            target_url = api_url or item.get("api_url") or "http://localhost:8000"
            payload = item.get("payload") or {}
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    f"{target_url.rstrip('/')}/api/tracking/sync",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                    },
                )
            if resp.status_code in (200, 201):
                q_file.unlink(missing_ok=True)
                flushed += 1
            else:
                failed += 1
        except Exception:
            failed += 1

    remaining = len(list(_QUEUE_DIR.glob("*.json")))
    return {"flushed": flushed, "failed": failed, "remaining": remaining}
