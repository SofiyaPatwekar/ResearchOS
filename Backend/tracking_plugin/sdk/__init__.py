"""
ResearchOS Python Tracking SDK
Non-invasive experiment, dataset, preprocessing, and pipeline tracking for ML research.
"""
import atexit
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

from .buffer import buffer
from .cli import load_saved_config
from .consent import (
    ConsentConfig,
    flush_pending_batches as _flush_pending,
    format_session_checklist,
    prompt_session_consent,
    sync_batch_to_backend,
)
from .environment import capture_environment
from .fingerprint import compute_dataframe_sha256, compute_sha256
from .instrumentation import normalize_metric_value, patch_all, unpatch_all

_saved_cfg = load_saved_config()
_CURRENT_SESSION_ID: Optional[str] = None
_API_URL: str = os.getenv("RESEARCHOS_API_URL") or _saved_cfg.get("api_url") or "http://localhost:8000"
_AUTH_TOKEN: str = os.getenv("RESEARCHOS_TOKEN") or _saved_cfg.get("token") or ""
_ATEXIT_REGISTERED: bool = False


def _on_process_exit():
    """Natural breakpoint cleanup: restores hooks and reminds if un-synced events remain."""
    try:
        if buffer.is_active:
            unpatch_all()
            buffer.stop_session()
            summary = buffer.get_summary()
            has_events = bool(
                summary.get("datasets_touched")
                or summary.get("experiments_run")
                or summary.get("preprocessing_steps")
            )
            if has_events:
                print("\n" + format_session_checklist(summary))
                print(
                    "[ResearchOS SDK] Session ended without sync. "
                    "Call researchos.sync() or stop(auto_sync=True) to upload confirmed metadata."
                )
    except Exception:
        pass


def init(
    project: Optional[str] = None,
    project_id: Optional[str] = None,
    api_url: Optional[str] = None,
    token: Optional[str] = None,
    **kwargs,
) -> str:
    """Alias for start() supporting `ros.init(project=...)` ergonomics."""
    return start(
        project_id=project_id or project,
        api_url=api_url,
        token=token,
        **kwargs,
    )


def start(
    project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    api_url: Optional[str] = None,
    token: Optional[str] = None,
    track_datasets: bool = True,
    track_models: bool = True,
    track_preprocessing: bool = True,
    track_metrics: bool = True,
) -> str:
    """
    Activates passive research tracking for the current Python session.
    """
    global _CURRENT_SESSION_ID, _API_URL, _AUTH_TOKEN, _ATEXIT_REGISTERED

    if api_url:
        _API_URL = api_url
    if token:
        _AUTH_TOKEN = token

    _CURRENT_SESSION_ID = session_id or f"ros-sdk-{uuid.uuid4().hex[:8]}"
    buffer.start_session(
        _CURRENT_SESSION_ID,
        project_id or "",
        tracking_config={
            "track_datasets": track_datasets,
            "track_models": track_models,
            "track_preprocessing": track_preprocessing,
            "track_metrics": track_metrics,
        },
    )
    buffer.set_environment(capture_environment())
    patch_all()

    if not _ATEXIT_REGISTERED:
        atexit.register(_on_process_exit)
        _ATEXIT_REGISTERED = True

    print(f"[ResearchOS SDK] Tracking activated. Session: {_CURRENT_SESSION_ID}")
    return _CURRENT_SESSION_ID


def log_metrics(metrics: Dict[str, Any], model_name: Optional[str] = None) -> bool:
    """Log evaluation metrics dict (0-1 values for accuracy/precision/recall/f1 are auto-scaled to 0-100%)."""
    return buffer.log_metrics(metrics, model_name=model_name)


def stop(
    auto_prompt: bool = True,
    auto_sync: bool = False,
    interactive: bool = False,
    consent: Optional[ConsentConfig] = None,
) -> Dict[str, Any]:
    """
    Deactivates research tracking, restores original functions, and presents
    the natural breakpoint session checklist.
    """
    unpatch_all()
    buffer.stop_session()
    summary = buffer.get_summary()
    active_consent = consent or ConsentConfig()

    if interactive:
        confirmed = prompt_session_consent(summary, active_consent)
        if confirmed is None:
            print("[ResearchOS SDK] Sync cancelled by user. Nothing transmitted.")
            return summary
        active_consent = confirmed
        auto_sync = True
    elif auto_prompt:
        print("\n" + format_session_checklist(summary, active_consent) + "\n")

    if auto_sync and _AUTH_TOKEN:
        res = sync_batch_to_backend(_API_URL, _AUTH_TOKEN, summary, active_consent)
        print(f"[ResearchOS SDK] Session synced: {res.get('status')}")
        return res

    return summary


def sync(
    token: Optional[str] = None,
    api_url: Optional[str] = None,
    consent: Optional[ConsentConfig] = None,
) -> Dict[str, Any]:
    """Explicitly transmits captured session events to the ResearchOS backend."""
    t = token or _AUTH_TOKEN
    url = api_url or _API_URL
    summary = buffer.get_summary()
    return sync_batch_to_backend(url, t, summary, consent)


def flush_pending(token: Optional[str] = None, api_url: Optional[str] = None) -> Dict[str, Any]:
    """Retries previously confirmed offline batches."""
    return _flush_pending(api_url=api_url or _API_URL, token=token or _AUTH_TOKEN)


def status() -> Dict[str, Any]:
    """Returns current tracking buffer status."""
    return buffer.get_summary()


def log_metric(name: str, value: Any, step: Optional[int] = None, model_name: Optional[str] = None) -> bool:
    """Explicitly logs an evaluation or training metric onto the matching/latest experiment."""
    norm = normalize_metric_value(name, value)
    if norm is None:
        return False
    ok = buffer.log_metrics({name: norm}, model_name=model_name)
    if step is not None:
        buffer.append_epoch_metric({"epoch": step, name: norm})
    return ok


def log_epoch(epoch: int, **metrics: Any):
    """Logs epoch-level training/validation curves (useful for custom PyTorch loops)."""
    entry: Dict[str, Any] = {"epoch": epoch}
    for k, v in metrics.items():
        try:
            entry[k] = round(float(v), 4)
        except (TypeError, ValueError):
            pass

    train_acc_raw = metrics.get("trainAcc", metrics.get("accuracy", metrics.get("acc")))
    val_acc_raw = metrics.get("valAcc", metrics.get("val_accuracy", metrics.get("val_acc")))
    train_loss_raw = metrics.get("trainLoss", metrics.get("loss"))
    val_loss_raw = metrics.get("valLoss", metrics.get("val_loss"))

    if train_acc_raw is not None:
        entry["trainAcc"] = normalize_metric_value("accuracy", train_acc_raw)
    if val_acc_raw is not None:
        entry["valAcc"] = normalize_metric_value("accuracy", val_acc_raw)
    if train_loss_raw is not None:
        try:
            entry["trainLoss"] = round(float(train_loss_raw), 4)
        except (TypeError, ValueError):
            pass
    if val_loss_raw is not None:
        try:
            entry["valLoss"] = round(float(val_loss_raw), 4)
        except (TypeError, ValueError):
            pass

    buffer.append_epoch_metric(entry)
    latest: Dict[str, Any] = {}
    for k in ("val_accuracy", "valAcc", "accuracy", "trainAcc", "acc"):
        if k in metrics:
            norm = normalize_metric_value("accuracy", metrics[k])
            if norm is not None:
                latest["accuracy"] = norm
            break
    for k in ("val_loss", "valLoss", "loss", "trainLoss"):
        if k in metrics:
            try:
                latest["loss"] = round(float(metrics[k]), 4)
            except (TypeError, ValueError):
                pass
            break
    if latest:
        buffer.update_latest_experiment_metrics(latest)


def log_confusion_matrix(
    y_true: Any,
    y_pred: Any,
    labels: Optional[Any] = None,
    model_name: Optional[str] = None,
) -> bool:
    """Computes and attaches a confusion matrix + class labels to the active/matching experiment."""
    try:
        from sklearn.metrics import confusion_matrix as sk_cm
        mat = sk_cm(y_true, y_pred)
        mat_list = [[int(x) for x in row] for row in mat.tolist()]
    except Exception:
        return False

    if labels is not None:
        lbl_list = [str(lb) for lb in labels]
    else:
        uniq = sorted({*list(y_true), *list(y_pred)}, key=lambda v: str(v))
        lbl_list = [str(u) for u in uniq] if len(uniq) == len(mat_list) else [f"Class {i}" for i in range(len(mat_list))]

    return buffer.update_latest_experiment_fields(
        {"confusion_matrix": mat_list, "confusion_labels": lbl_list},
        model_name=model_name,
    )


def log_roc_curve(
    y_true: Any,
    y_score: Any,
    model_name: Optional[str] = None,
) -> bool:
    """Computes ROC curve points and AUC score for binary classification and attaches them to an experiment."""
    try:
        from sklearn.metrics import roc_auc_score, roc_curve as sk_roc
        fpr, tpr, _ = sk_roc(y_true, y_score)
        auc_val = round(float(roc_auc_score(y_true, y_score)), 4)
    except Exception:
        return False

    pairs = list(zip(fpr, tpr))
    if len(pairs) > 60:
        step = (len(pairs) - 1) / 59.0
        indices = sorted({round(i * step) for i in range(60)})
        pairs = [pairs[idx] for idx in indices]
    pts = [{"fpr": round(float(f), 4), "tpr": round(float(t), 4)} for f, t in pairs]

    ok = buffer.update_latest_experiment_fields({"roc_curve": pts}, model_name=model_name)
    buffer.log_metrics({"auc": auc_val}, model_name=model_name)
    return ok


def log_params(params: Dict[str, Any]):
    """Explicitly logs hyperparameter key-values onto the active/latest experiment."""
    clean = {
        str(k): (v if isinstance(v, (int, float, str, bool)) or v is None else str(v))
        for k, v in (params or {}).items()
    }
    buffer.update_latest_experiment_params(clean)


def log_dataset(source: Any, name: Optional[str] = None, version: Optional[str] = None):
    """Explicitly logs a file path or in-memory DataFrame into the active session."""
    if isinstance(source, (str, Path)):
        p = Path(source)
        exists = p.exists() and p.is_file()
        buffer.add_dataset_event({
            "name": name or p.name,
            "path": str(p.resolve()) if exists else str(source),
            "format": p.suffix.lstrip(".") or "file",
            "sha256": compute_sha256(p) if exists else "",
            "size_bytes": p.stat().st_size if exists else 0,
            "version": version or "V1",
        })
        return

    rows = len(source) if hasattr(source, "__len__") else 0
    cols = len(source.columns) if hasattr(source, "columns") else 0
    col_names = [str(c) for c in source.columns][:100] if hasattr(source, "columns") else []
    buffer.add_dataset_event({
        "name": name or "in_memory_dataset",
        "path": "<memory>",
        "format": "dataframe",
        "sha256": compute_dataframe_sha256(source),
        "rows_count": rows,
        "columns_count": cols,
        "columns": col_names,
        "size_bytes": 0,
        "version": version or "V1",
    })


def watch(model: Any, name: Optional[str] = None):
    """Registers a PyTorch/custom model into the active tracking session."""
    model_name = name or model.__class__.__name__
    param_count = None
    try:
        if hasattr(model, "parameters"):
            param_count = sum(p.numel() for p in model.parameters())
    except Exception:
        pass
    buffer.add_experiment_event({
        "name": f"{model_name} Run",
        "model_name": model_name,
        "framework": "PyTorch" if "torch" in model.__class__.__module__ else "Python",
        "module": model.__class__.__module__,
        "hyperparams": {"trainable_params": param_count} if param_count is not None else {},
        "status": "running",
    })
    return model


@contextmanager
def experiment(
    name: str,
    model: Optional[str] = None,
    framework: Optional[str] = None,
    hyperparams: Optional[Dict[str, Any]] = None,
):
    """
    Context manager grouping model training and explicit metric logging:
    with ros.experiment("bert-large-v3"):
        model.fit(X_train, y_train)
        ros.log_metric("accuracy", 0.942)
    """
    if not buffer.is_active:
        start()
    run_id = buffer.begin_experiment_scope(
        name,
        metadata={"model": model, "framework": framework, "hyperparams": hyperparams or {}},
    )
    t0 = time.perf_counter()
    try:
        yield run_id
        buffer.end_experiment_scope(run_id, status="completed", duration_seconds=time.perf_counter() - t0)
    except Exception:
        buffer.end_experiment_scope(run_id, status="failed", duration_seconds=time.perf_counter() - t0)
        raise


@contextmanager
def track(
    project_id: Optional[str] = None,
    auto_sync: bool = False,
    token: Optional[str] = None,
    consent: Optional[ConsentConfig] = None,
):
    """Context manager for scoped research tracking."""
    sid = start(project_id=project_id, token=token)
    try:
        yield sid
    finally:
        stop(auto_sync=auto_sync, consent=consent)


# Backward-compatible namespace for `from Backend.tracking_plugin.sdk import tracker`
tracker = SimpleNamespace(
    init=init,
    start=start,
    stop=stop,
    sync=sync,
    status=status,
    track=track,
    experiment=experiment,
    log_metric=log_metric,
    log_metrics=log_metrics,
    log_params=log_params,
    log_dataset=log_dataset,
    log_epoch=log_epoch,
    log_confusion_matrix=log_confusion_matrix,
    log_roc_curve=log_roc_curve,
    watch=watch,
    flush_pending=flush_pending,
    ConsentConfig=ConsentConfig,
)

__all__ = [
    "ConsentConfig",
    "init",
    "start",
    "stop",
    "sync",
    "status",
    "track",
    "experiment",
    "log_metric",
    "log_metrics",
    "log_params",
    "log_dataset",
    "log_epoch",
    "log_confusion_matrix",
    "log_roc_curve",
    "watch",
    "flush_pending",
    "tracker",
]
