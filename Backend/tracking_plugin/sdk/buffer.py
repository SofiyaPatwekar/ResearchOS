import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_metric_value(key: str, val: Any) -> Any:
    """Convert 0-1 percentage metrics (accuracy/precision/recall/f1) to 0-100 scale."""
    if not isinstance(val, (int, float)):
        return val
    if key in ("accuracy", "precision", "recall", "f1"):
        num = float(val)
        if 0.0 <= num <= 1.0:
            return round(num * 100.0, 2)
        return round(num, 2)
    if key == "loss":
        return round(float(val), 4)
    return val


class SessionBuffer:
    """
    Thread-safe in-memory buffer storing captured research events during an active tracking session.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.session_id: str = ""
        self.project_id: str = ""
        self.started_at: Optional[str] = None
        self.is_active: bool = False
        self.datasets: List[Dict[str, Any]] = []
        self.experiments: List[Dict[str, Any]] = []
        self.preprocessing: List[Dict[str, Any]] = []
        self.environment: Dict[str, Any] = {}
        self.active_experiment_id: Optional[str] = None
        self.tracking_config: Dict[str, bool] = {
            "track_datasets": True,
            "track_models": True,
            "track_preprocessing": True,
            "track_metrics": True,
        }

    def start_session(
        self,
        session_id: str,
        project_id: str = "",
        tracking_config: Optional[Dict[str, bool]] = None,
    ):
        with self._lock:
            self.session_id = session_id
            self.project_id = project_id
            self.started_at = _utc_now_iso()
            self.is_active = True
            self.datasets.clear()
            self.experiments.clear()
            self.preprocessing.clear()
            self.environment = {}
            self.active_experiment_id = None
            if tracking_config:
                self.tracking_config.update(tracking_config)

    def stop_session(self):
        with self._lock:
            self.is_active = False
            self.active_experiment_id = None

    def set_environment(self, env: Dict[str, Any]):
        with self._lock:
            self.environment = dict(env)

    def begin_experiment_scope(self, name: str, metadata: Optional[Dict[str, Any]] = None) -> str:
        with self._lock:
            run_id = f"run-{uuid.uuid4().hex[:8]}"
            self.active_experiment_id = run_id
            event = {
                "run_id": run_id,
                "name": name,
                "model_name": (metadata or {}).get("model") or name,
                "framework": (metadata or {}).get("framework") or "Python",
                "hyperparams": dict((metadata or {}).get("hyperparams") or {}),
                "metrics": {},
                "metrics_history": [],
                "status": "running",
                "duration_seconds": 0.0,
                "duration_str": "0s",
                "dataset_refs": [d.get("sha256") or d.get("name") for d in self.datasets],
                "timestamp": _utc_now_iso(),
            }
            self.experiments.append(event)
            return run_id

    def end_experiment_scope(self, run_id: str, status: str = "completed", duration_seconds: Optional[float] = None):
        with self._lock:
            for exp in reversed(self.experiments):
                if exp.get("run_id") == run_id:
                    exp["status"] = status
                    if duration_seconds is not None and (exp.get("duration_seconds") or 0) == 0:
                        exp["duration_seconds"] = round(duration_seconds, 3)
                        exp["duration_str"] = f"{round(duration_seconds, 3)}s"
                    break
            if self.active_experiment_id == run_id:
                self.active_experiment_id = None

    def add_dataset_event(self, event: Dict[str, Any]):
        with self._lock:
            if not self.is_active or not self.tracking_config.get("track_datasets", True):
                return
            sha = event.get("sha256")
            path = event.get("path")
            name = event.get("name")
            for existing in self.datasets:
                if sha and existing.get("sha256") == sha:
                    return
                if not sha and path and existing.get("path") == path:
                    return
                if not sha and not path and name and existing.get("name") == name:
                    return
            entry = dict(event)
            entry["timestamp"] = _utc_now_iso()
            self.datasets.append(entry)

    def add_experiment_event(self, event: Dict[str, Any]) -> Optional[str]:
        with self._lock:
            if not self.is_active or not self.tracking_config.get("track_models", True):
                return None

            dataset_refs = [
                d.get("sha256") or d.get("name")
                for d in self.datasets
                if d.get("sha256") or d.get("name")
            ]

            # If inside an explicit `with ros.experiment(...)` scope, enrich it if still generic
            if self.active_experiment_id:
                for exp in reversed(self.experiments):
                    if exp.get("run_id") == self.active_experiment_id and not exp.get("_model_bound"):
                        exp.update({
                            "model_name": event.get("model_name") or exp.get("model_name"),
                            "framework": event.get("framework") or exp.get("framework"),
                            "module": event.get("module"),
                            "hyperparams": {**exp.get("hyperparams", {}), **dict(event.get("hyperparams") or {})},
                            "sample_size": event.get("sample_size"),
                            "feature_count": event.get("feature_count"),
                            "duration_seconds": event.get("duration_seconds", 0.0),
                            "duration_str": event.get("duration_str", "0s"),
                            "metrics": {**exp.get("metrics", {}), **dict(event.get("metrics") or {})},
                            "metrics_history": event.get("metrics_history") or exp.get("metrics_history", []),
                            "roc_curve": event.get("roc_curve") or exp.get("roc_curve", []),
                            "confusion_matrix": event.get("confusion_matrix") or exp.get("confusion_matrix", []),
                            "confusion_labels": event.get("confusion_labels") or exp.get("confusion_labels", []),
                            "dataset_refs": dataset_refs,
                            "status": event.get("status", "completed"),
                            "_model_bound": True,
                        })
                        return exp["run_id"]

            entry = dict(event)
            entry.setdefault("run_id", f"run-{uuid.uuid4().hex[:8]}")
            entry.setdefault("metrics", {})
            entry.setdefault("metrics_history", [])
            entry.setdefault("roc_curve", [])
            entry.setdefault("confusion_matrix", [])
            entry.setdefault("confusion_labels", [])
            entry.setdefault("status", "completed")
            entry["dataset_refs"] = event.get("dataset_refs") or dataset_refs
            entry["timestamp"] = _utc_now_iso()
            self.experiments.append(entry)
            return entry["run_id"]

    def update_latest_experiment_metrics(self, metrics: Dict[str, Any], run_id: Optional[str] = None):
        with self._lock:
            if not self.is_active or not self.tracking_config.get("track_metrics", True):
                return
            target = None
            target_id = run_id or self.active_experiment_id
            if target_id:
                for exp in reversed(self.experiments):
                    if exp.get("run_id") == target_id:
                        target = exp
                        break
            if target is None and self.experiments:
                target = self.experiments[-1]
            if target is not None:
                target.setdefault("metrics", {}).update(metrics)

    def update_latest_experiment_params(self, params: Dict[str, Any], run_id: Optional[str] = None):
        with self._lock:
            if not self.is_active:
                return
            target = None
            target_id = run_id or self.active_experiment_id
            if target_id:
                for exp in reversed(self.experiments):
                    if exp.get("run_id") == target_id:
                        target = exp
                        break
            if target is None and self.experiments:
                target = self.experiments[-1]
            if target is not None:
                target.setdefault("hyperparams", {}).update(params)

    def append_epoch_metric(self, epoch_entry: Dict[str, Any], run_id: Optional[str] = None):
        with self._lock:
            if not self.is_active:
                return
            target = None
            target_id = run_id or self.active_experiment_id
            if target_id:
                for exp in reversed(self.experiments):
                    if exp.get("run_id") == target_id:
                        target = exp
                        break
            if target is None and self.experiments:
                target = self.experiments[-1]
            if target is not None:
                target.setdefault("metrics_history", []).append(epoch_entry)

    def update_latest_experiment_fields(
        self,
        fields: Dict[str, Any],
        model_name: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> bool:
        """Attaches structured artifacts (roc_curve, confusion_matrix, confusion_labels) to an experiment."""
        with self._lock:
            if not self.is_active or not self.experiments:
                return False
            target = None
            if model_name:
                for exp in reversed(self.experiments):
                    if exp.get("model_name") == model_name or exp.get("name") == model_name:
                        target = exp
                        break
            if target is None:
                target_id = run_id or self.active_experiment_id
                if target_id:
                    for exp in reversed(self.experiments):
                        if exp.get("run_id") == target_id:
                            target = exp
                            break
            if target is None:
                target = self.experiments[-1]
            target.update(fields)
            return True

    def log_metrics(self, metrics: Dict[str, Any], model_name: Optional[str] = None) -> bool:
        """Attach evaluation metrics to the matching (or latest) tracked experiment."""
        with self._lock:
            if not self.experiments:
                return False
            target = None
            if model_name:
                for exp in reversed(self.experiments):
                    if exp.get("model_name") == model_name or exp.get("name") == model_name:
                        target = exp
                        break
            if target is None and self.active_experiment_id:
                for exp in reversed(self.experiments):
                    if exp.get("run_id") == self.active_experiment_id:
                        target = exp
                        break
            if target is None:
                target = self.experiments[-1]

            norm_dict: Dict[str, Any] = {}
            for k, v in metrics.items():
                if v is None:
                    continue
                norm_dict[k] = _normalize_metric_value(k, v)
            target.setdefault("metrics", {}).update(norm_dict)
            return True

    def add_preprocessing_event(self, event: Dict[str, Any]):
        with self._lock:
            if not self.is_active or not self.tracking_config.get("track_preprocessing", True):
                return
            entry = dict(event)
            entry["timestamp"] = _utc_now_iso()
            self.preprocessing.append(entry)

    def get_summary(self) -> Dict[str, Any]:
        with self._lock:
            clean_experiments = []
            for exp in self.experiments:
                copy_exp = {k: v for k, v in exp.items() if not k.startswith("_")}
                clean_experiments.append(copy_exp)
            return {
                "session_id": self.session_id,
                "project_id": self.project_id,
                "started_at": self.started_at,
                "is_active": self.is_active,
                "datasets_touched": [dict(d) for d in self.datasets],
                "experiments_run": clean_experiments,
                "preprocessing_steps": [dict(p) for p in self.preprocessing],
                "environment": dict(self.environment),
            }


# Global singleton buffer
buffer = SessionBuffer()
