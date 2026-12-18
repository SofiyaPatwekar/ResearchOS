import functools
import importlib
import os
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .buffer import buffer
from .fingerprint import compute_dataframe_sha256, compute_sha256

# Storage for original unpatched symbols: key -> (target_obj_or_cls, attr_name, orig_fn)
_ORIGINAL_ATTRS: List[Tuple[Any, str, Any]] = []
_PATCHED_KEYS: set = set()
_IS_INSTRUMENTED = False
_PATCH_LOCK = threading.Lock()
_HOOK_STATE = threading.local()

_PCT_METRICS = {"accuracy", "precision", "recall", "f1"}


def _debug_log(msg: str):
    if os.getenv("RESEARCHOS_DEBUG", "").lower() in ("1", "true", "yes"):
        print(f"[ResearchOS SDK Debug] {msg}")


def _get_depth() -> int:
    return getattr(_HOOK_STATE, "depth", 0)


def _enter_hook() -> int:
    depth = _get_depth() + 1
    _HOOK_STATE.depth = depth
    return depth


def _exit_hook():
    _HOOK_STATE.depth = max(0, _get_depth() - 1)


def normalize_metric_value(metric_name: str, value: Any) -> Optional[float]:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if metric_name in _PCT_METRICS and 0.0 <= num <= 1.0:
        return round(num * 100.0, 2)
    if metric_name in _PCT_METRICS:
        return round(num, 2)
    return round(num, 4)


def _patch_attr(target: Any, attr: str, wrapper_fn: Any, key: str):
    if key in _PATCHED_KEYS:
        return
    orig = getattr(target, attr, None)
    if orig is None or not callable(orig):
        return
    wrapped = wrapper_fn(orig)
    _ORIGINAL_ATTRS.append((target, attr, orig))
    _PATCHED_KEYS.add(key)
    setattr(target, attr, wrapped)

    # Also rebind top-level script/notebook imports in __main__ if bound before ros.start()
    if isinstance(target, types.ModuleType):
        main_mod = sys.modules.get("__main__")
        if main_mod is not None:
            for alias_name, alias_val in list(vars(main_mod).items()):
                if alias_val is orig:
                    _ORIGINAL_ATTRS.append((main_mod, alias_name, orig))
                    setattr(main_mod, alias_name, wrapped)


def _extract_shape(obj: Any) -> Tuple[Optional[int], Optional[int]]:
    if hasattr(obj, "shape"):
        try:
            shape = obj.shape
            rows = int(shape[0]) if len(shape) > 0 else None
            cols = int(shape[1]) if len(shape) > 1 else 1
            return rows, cols
        except Exception:
            pass
    if hasattr(obj, "__len__"):
        try:
            return len(obj), None
        except Exception:
            pass
    return None, None


def _extract_hyperparams(estimator: Any) -> Dict[str, Any]:
    hyperparams: Dict[str, Any] = {}
    if hasattr(estimator, "get_params"):
        try:
            raw_params = estimator.get_params(deep=False)
            for k, v in raw_params.items():
                if isinstance(v, (int, float, str, bool)) or v is None:
                    hyperparams[k] = v
                else:
                    hyperparams[k] = str(v)
        except Exception:
            pass
    return hyperparams


# ── Data Loader Wrappers ─────────────────────────────────────────────────────

def _wrap_tabular_loader(fmt_name: str, source_kw: str = "filepath_or_buffer"):
    def decorator(orig_fn):
        @functools.wraps(orig_fn)
        def wrapper(*args, **kwargs):
            depth = _enter_hook()
            try:
                res = orig_fn(*args, **kwargs)
            finally:
                _exit_hook()

            if depth == 1:
                try:
                    file_arg = args[0] if len(args) > 0 else kwargs.get(source_kw)
                    rows, cols = _extract_shape(res)
                    col_names: List[str] = []
                    dtypes: Dict[str, str] = {}

                    if hasattr(res, "columns"):
                        col_names = [str(c) for c in res.columns][:100]
                    if hasattr(res, "dtypes"):
                        try:
                            for col_k, dt in list(res.dtypes.items())[:100]:
                                dtypes[str(col_k)] = str(dt)
                        except Exception:
                            pass

                    if isinstance(file_arg, (str, Path)):
                        file_path = Path(file_arg)
                        exists = file_path.exists() and file_path.is_file()
                        sha = compute_sha256(file_path) if exists else ""
                        file_size = file_path.stat().st_size if exists else 0
                        name = file_path.name
                        path_str = str(file_path.resolve()) if exists else str(file_arg)
                    else:
                        sha = compute_dataframe_sha256(res)
                        file_size = 0
                        name = f"{fmt_name}_query_dataset"
                        path_str = f"<{fmt_name}>"

                    profile_meta: Dict[str, Any] = {}
                    try:
                        import pandas as pd
                        if isinstance(res, pd.DataFrame) and len(res) > 0 and len(res.columns) > 0:
                            from dataset_versioning.profiler import profile_dataset
                            profile_meta = profile_dataset(res, file_size)
                    except Exception:
                        # Lightweight pure-pandas fallback when SDK is installed standalone outside Backend
                        try:
                            if hasattr(res, "isnull") and hasattr(res, "columns") and len(res) > 0:
                                total_r = len(res)
                                total_c = len(res.columns)
                                total_nulls = int(res.isnull().sum().sum())
                                miss_pct = round((total_nulls / max(1, total_r * total_c)) * 100, 2)
                                dup_cnt = int(res.duplicated().sum()) if hasattr(res, "duplicated") else 0
                                dup_pct = round((dup_cnt / max(1, total_r)) * 100, 2)
                                col_schema = []
                                for c in list(res.columns)[:100]:
                                    s = res[c]
                                    dt = str(s.dtype)
                                    ftype = "Integer" if "int" in dt else "Float" if "float" in dt else "Boolean" if "bool" in dt else "DateTime" if "datetime" in dt else "String / Categorical"
                                    nc = int(s.isnull().sum())
                                    col_schema.append({
                                        "name": str(c),
                                        "type": ftype,
                                        "raw_type": dt,
                                        "null_count": nc,
                                        "null_pct": round((nc / total_r) * 100, 1),
                                        "unique_count": int(s.nunique(dropna=True)),
                                    })
                                comp = max(0.0, round(100.0 - miss_pct, 1))
                                uniq = max(0.0, round(100.0 - dup_pct, 1))
                                q_score = max(5, min(100, int(round(comp * 0.5 + uniq * 0.5))))
                                profile_meta = {
                                    "quality_score": q_score,
                                    "missing_values_pct": miss_pct,
                                    "duplicates_pct": dup_pct,
                                    "column_schema": col_schema,
                                    "quality_breakdown": [
                                        {"label": "Completeness", "metric": "Completeness", "score": comp, "status": "Good" if comp >= 90 else "Review", "issues": total_nulls, "detail": "No missing cells detected." if total_nulls == 0 else f"{total_nulls} missing cells ({miss_pct}%)."},
                                        {"label": "Uniqueness", "metric": "Uniqueness", "score": uniq, "status": "Good" if uniq >= 90 else "Warning", "issues": dup_cnt, "detail": "All rows are unique." if dup_cnt == 0 else f"{dup_cnt} duplicate rows ({dup_pct}%)."},
                                    ],
                                }
                        except Exception:
                            pass

                    buffer.add_dataset_event({
                        "name": name,
                        "path": path_str,
                        "format": fmt_name,
                        "sha256": sha,
                        "rows_count": rows or 0,
                        "columns_count": cols or 0,
                        "columns": col_names,
                        "dtypes": dtypes,
                        "size_bytes": file_size,
                        **({k: v for k, v in profile_meta.items() if k in ("quality_score", "quality_breakdown", "column_schema", "missing_values_pct", "duplicates_pct", "size_str")}),
                    })
                except Exception as exc:
                    _debug_log(f"Data loader hook error ({fmt_name}): {exc}")

            return res

        return wrapper

    return decorator


# ── Model Fit & Score Wrappers ───────────────────────────────────────────────

def _wrap_estimator_fit(framework: str):
    def decorator(orig_fit):
        @functools.wraps(orig_fit)
        def wrapper(self, *args, **kwargs):
            depth = _enter_hook()
            start_time = time.perf_counter()
            try:
                res = orig_fit(self, *args, **kwargs)
            finally:
                _exit_hook()
            duration = round(time.perf_counter() - start_time, 3)

            if depth == 1:
                try:
                    model_name = self.__class__.__name__
                    module_name = self.__class__.__module__
                    hyperparams = _extract_hyperparams(self)
                    sample_size, feature_count = _extract_shape(args[0]) if args else (None, None)

                    buffer.add_experiment_event({
                        "name": f"{model_name} Run",
                        "model_name": model_name,
                        "framework": framework,
                        "module": module_name,
                        "hyperparams": hyperparams,
                        "sample_size": sample_size,
                        "feature_count": feature_count,
                        "duration_seconds": duration,
                        "duration_str": f"{duration}s",
                        "status": "completed",
                    })
                except Exception as exc:
                    _debug_log(f"Model fit hook error ({framework}): {exc}")

            return res

        return wrapper

    return decorator


def _wrap_estimator_score(orig_score):
    @functools.wraps(orig_score)
    def wrapper(self, *args, **kwargs):
        score_val = orig_score(self, *args, **kwargs)
        try:
            estimator_type = getattr(self, "_estimator_type", "")
            if estimator_type == "classifier":
                norm = normalize_metric_value("accuracy", score_val)
                if norm is not None:
                    buffer.update_latest_experiment_metrics({"accuracy": norm})
            elif estimator_type == "regressor":
                norm = normalize_metric_value("r2", score_val)
                if norm is not None:
                    buffer.update_latest_experiment_metrics({"r2": norm})
        except Exception as exc:
            _debug_log(f"Estimator score hook error: {exc}")
        return score_val

    return wrapper


def _wrap_metric_fn(metric_key: str):
    def decorator(orig_fn):
        @functools.wraps(orig_fn)
        def wrapper(*args, **kwargs):
            val = orig_fn(*args, **kwargs)
            try:
                norm = normalize_metric_value(metric_key, val)
                if norm is not None:
                    updates = {metric_key: norm}
                    if metric_key == "roc_auc":
                        updates["auc"] = norm
                    buffer.update_latest_experiment_metrics(updates)
            except Exception as exc:
                _debug_log(f"Metric hook error ({metric_key}): {exc}")
            return val

        return wrapper

    return decorator


def _downsample_roc_points(fpr_seq: Any, tpr_seq: Any, max_points: int = 60) -> List[Dict[str, float]]:
    pairs = list(zip(fpr_seq, tpr_seq))
    if len(pairs) > max_points:
        step = (len(pairs) - 1) / (max_points - 1)
        indices = sorted({round(i * step) for i in range(max_points)})
        pairs = [pairs[idx] for idx in indices]
    return [{"fpr": round(float(f), 4), "tpr": round(float(t), 4)} for f, t in pairs]


def _wrap_confusion_matrix_fn(orig_fn):
    @functools.wraps(orig_fn)
    def wrapper(*args, **kwargs):
        mat = orig_fn(*args, **kwargs)
        try:
            mat_list = [[int(x) for x in row] for row in mat.tolist()]
            raw_labels = kwargs.get("labels")
            if raw_labels is not None:
                labels = [str(lb) for lb in raw_labels]
            else:
                y_true = args[0] if len(args) > 0 else kwargs.get("y_true")
                y_pred = args[1] if len(args) > 1 else kwargs.get("y_pred")
                uniq = set()
                if y_true is not None:
                    uniq.update(list(y_true))
                if y_pred is not None:
                    uniq.update(list(y_pred))
                labels = [str(x) for x in sorted(uniq, key=lambda v: str(v))] if len(uniq) == len(mat_list) else [
                    f"Class {i}" for i in range(len(mat_list))
                ]
            buffer.update_latest_experiment_fields({
                "confusion_matrix": mat_list,
                "confusion_labels": labels,
            })
        except Exception as exc:
            _debug_log(f"confusion_matrix hook error: {exc}")
        return mat

    return wrapper


def _wrap_roc_curve_fn(orig_fn):
    @functools.wraps(orig_fn)
    def wrapper(*args, **kwargs):
        res = orig_fn(*args, **kwargs)
        try:
            fpr, tpr, _ = res
            pts = _downsample_roc_points(fpr, tpr)
            auc_est = 0.0
            for i in range(1, len(fpr)):
                auc_est += float(fpr[i] - fpr[i - 1]) * (float(tpr[i]) + float(tpr[i - 1])) / 2.0
            buffer.update_latest_experiment_fields({"roc_curve": pts})
            buffer.update_latest_experiment_metrics({"auc": round(abs(auc_est), 4)})
        except Exception as exc:
            _debug_log(f"roc_curve hook error: {exc}")
        return res

    return wrapper


# ── Preprocessing Wrappers ───────────────────────────────────────────────────

def _wrap_preprocessing_transform(orig_fn):
    @functools.wraps(orig_fn)
    def wrapper(self, *args, **kwargs):
        depth = _enter_hook()
        start_time = time.perf_counter()
        try:
            res = orig_fn(self, *args, **kwargs)
        finally:
            _exit_hook()
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

        if depth == 1:
            try:
                in_shape = _extract_shape(args[0]) if args else (None, None)
                out_shape = _extract_shape(res)
                buffer.add_preprocessing_event({
                    "step_name": self.__class__.__name__,
                    "module": self.__class__.__module__,
                    "params": _extract_hyperparams(self),
                    "input_shape": list(in_shape),
                    "output_shape": list(out_shape),
                    "duration_ms": duration_ms,
                })
            except Exception as exc:
                _debug_log(f"Preprocessing hook error: {exc}")

        return res

    return wrapper


def _wrap_train_test_split(orig_fn):
    @functools.wraps(orig_fn)
    def wrapper(*args, **kwargs):
        depth = _enter_hook()
        start_time = time.perf_counter()
        try:
            res = orig_fn(*args, **kwargs)
        finally:
            _exit_hook()
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

        if depth == 1:
            try:
                in_shape = _extract_shape(args[0]) if args else (None, None)
                split_params = {
                    k: kwargs[k]
                    for k in ("test_size", "train_size", "random_state", "shuffle")
                    if k in kwargs
                }
                buffer.add_preprocessing_event({
                    "step_name": "train_test_split",
                    "module": "sklearn.model_selection",
                    "params": split_params,
                    "input_shape": list(in_shape),
                    "output_shape": [len(res)] if isinstance(res, (list, tuple)) else [],
                    "duration_ms": duration_ms,
                })
            except Exception as exc:
                _debug_log(f"train_test_split hook error: {exc}")
        return res

    return wrapper


# ── Optional Deep Learning / GBDT Wrappers ───────────────────────────────────

def _wrap_keras_fit(orig_fit):
    @functools.wraps(orig_fit)
    def wrapper(self, *args, **kwargs):
        depth = _enter_hook()
        start_time = time.perf_counter()
        try:
            history = orig_fit(self, *args, **kwargs)
        finally:
            _exit_hook()
        duration = round(time.perf_counter() - start_time, 3)

        if depth == 1:
            try:
                hist_dict = getattr(history, "history", {}) or {}
                epochs_run = len(next(iter(hist_dict.values()), []))
                metrics_history: List[Dict[str, Any]] = []
                for idx in range(epochs_run):
                    ep_entry: Dict[str, Any] = {"epoch": idx + 1}
                    for k, vals in hist_dict.items():
                        if idx < len(vals):
                            ep_entry[k] = round(float(vals[idx]), 4)
                    # Add normalized keys expected by ExperimentDetail TrainingTab
                    train_acc_raw = ep_entry.get("accuracy", ep_entry.get("acc"))
                    val_acc_raw = ep_entry.get("val_accuracy", ep_entry.get("val_acc"))
                    if train_acc_raw is not None:
                        ep_entry["trainAcc"] = normalize_metric_value("accuracy", train_acc_raw)
                    if val_acc_raw is not None:
                        ep_entry["valAcc"] = normalize_metric_value("accuracy", val_acc_raw)
                    if "loss" in ep_entry:
                        ep_entry["trainLoss"] = ep_entry["loss"]
                    if "val_loss" in ep_entry:
                        ep_entry["valLoss"] = ep_entry["val_loss"]
                    metrics_history.append(ep_entry)

                final_metrics: Dict[str, Any] = {}
                for k in ("accuracy", "acc", "val_accuracy", "val_acc"):
                    if k in hist_dict and hist_dict[k]:
                        final_metrics["accuracy"] = normalize_metric_value("accuracy", hist_dict[k][-1])
                for k in ("val_loss", "loss"):
                    if k in hist_dict and hist_dict[k]:
                        final_metrics["loss"] = round(float(hist_dict[k][-1]), 4)
                        break

                hyperparams = {
                    "epochs": kwargs.get("epochs", epochs_run),
                    "batch_size": kwargs.get("batch_size", 32),
                    "optimizer": self.optimizer.__class__.__name__ if getattr(self, "optimizer", None) else "Unknown",
                }
                sample_size, feature_count = _extract_shape(args[0]) if args else (None, None)

                buffer.add_experiment_event({
                    "name": f"{self.__class__.__name__} Run",
                    "model_name": getattr(self, "name", None) or self.__class__.__name__,
                    "framework": "TensorFlow/Keras",
                    "module": self.__class__.__module__,
                    "hyperparams": hyperparams,
                    "metrics": final_metrics,
                    "metrics_history": metrics_history,
                    "sample_size": sample_size,
                    "feature_count": feature_count,
                    "duration_seconds": duration,
                    "duration_str": f"{duration}s",
                    "status": "completed",
                })
            except Exception as exc:
                _debug_log(f"Keras fit hook error: {exc}")

        return history

    return wrapper


def _wrap_gbdt_train(framework: str):
    def decorator(orig_train):
        @functools.wraps(orig_train)
        def wrapper(params, *args, **kwargs):
            depth = _enter_hook()
            start_time = time.perf_counter()
            try:
                res = orig_train(params, *args, **kwargs)
            finally:
                _exit_hook()
            duration = round(time.perf_counter() - start_time, 3)

            if depth == 1:
                try:
                    clean_params = {
                        str(k): (v if isinstance(v, (int, float, str, bool)) or v is None else str(v))
                        for k, v in (params or {}).items()
                    }
                    buffer.add_experiment_event({
                        "name": f"{framework} Booster Run",
                        "model_name": f"{framework}Booster",
                        "framework": framework,
                        "module": orig_train.__module__,
                        "hyperparams": clean_params,
                        "duration_seconds": duration,
                        "duration_str": f"{duration}s",
                        "status": "completed",
                    })
                except Exception as exc:
                    _debug_log(f"GBDT train hook error ({framework}): {exc}")

            return res

        return wrapper

    return decorator


def _wrap_torch_save(orig_save):
    @functools.wraps(orig_save)
    def wrapper(obj, f, *args, **kwargs):
        res = orig_save(obj, f, *args, **kwargs)
        try:
            if isinstance(f, (str, Path)):
                p = Path(f)
                size_bytes = p.stat().st_size if p.exists() else 0
                buffer.update_latest_experiment_params({
                    "checkpoint_path": str(p),
                    "checkpoint_size_mb": round(size_bytes / (1024 * 1024), 3),
                })
        except Exception as exc:
            _debug_log(f"torch.save hook error: {exc}")
        return res

    return wrapper


def _wrap_hf_train(orig_train):
    @functools.wraps(orig_train)
    def wrapper(self, *args, **kwargs):
        depth = _enter_hook()
        start_time = time.perf_counter()
        try:
            res = orig_train(self, *args, **kwargs)
        finally:
            _exit_hook()
        duration = round(time.perf_counter() - start_time, 3)

        if depth == 1:
            try:
                model_cls = getattr(getattr(self, "model", None), "__class__", type(self)).__name__
                train_args = getattr(self, "args", None)
                hyperparams = {}
                if train_args is not None:
                    for attr in ("learning_rate", "num_train_epochs", "per_device_train_batch_size", "weight_decay"):
                        if hasattr(train_args, attr):
                            hyperparams[attr] = getattr(train_args, attr)
                metrics = {}
                raw_metrics = getattr(res, "metrics", None) or {}
                if "train_loss" in raw_metrics:
                    metrics["loss"] = round(float(raw_metrics["train_loss"]), 4)

                buffer.add_experiment_event({
                    "name": f"HF {model_cls} Train",
                    "model_name": model_cls,
                    "framework": "HuggingFace Transformers",
                    "module": self.__class__.__module__,
                    "hyperparams": hyperparams,
                    "metrics": metrics,
                    "duration_seconds": duration,
                    "duration_str": f"{duration}s",
                    "status": "completed",
                })
            except Exception as exc:
                _debug_log(f"HF Trainer.train hook error: {exc}")
        return res

    return wrapper


# ── Public Patch / Unpatch Lifecycle ─────────────────────────────────────────

def patch_all():
    global _IS_INSTRUMENTED
    with _PATCH_LOCK:
        if _IS_INSTRUMENTED:
            return

        # 1. Pandas data loaders
        try:
            import pandas as pd

            pandas_loaders = [
                ("read_csv", "csv", "filepath_or_buffer"),
                ("read_parquet", "parquet", "path"),
                ("read_excel", "excel", "io"),
                ("read_json", "json", "path_or_buf"),
                ("read_feather", "feather", "path"),
                ("read_sql", "sql", "sql"),
                ("read_sql_query", "sql", "sql"),
                ("read_sql_table", "sql", "table_name"),
            ]
            for fn_name, fmt, kw in pandas_loaders:
                _patch_attr(pd, fn_name, _wrap_tabular_loader(fmt, kw), f"pandas.{fn_name}")
        except ImportError:
            pass

        # 2. Polars & NumPy loaders (optional)
        try:
            pl = importlib.import_module("polars")

            _patch_attr(pl, "read_csv", _wrap_tabular_loader("csv", "source"), "polars.read_csv")
            _patch_attr(pl, "read_parquet", _wrap_tabular_loader("parquet", "source"), "polars.read_parquet")
        except ImportError:
            pass

        try:
            np = importlib.import_module("numpy")

            _patch_attr(np, "load", _wrap_tabular_loader("npy", "file"), "numpy.load")
        except ImportError:
            pass

        # 3. Scikit-learn estimators (registry + Pipeline + SearchCV)
        try:
            from sklearn.base import BaseEstimator
            from sklearn.utils import all_estimators

            def _find_defining_owner(cls_obj: type, attr_name: str) -> Optional[type]:
                for base in cls_obj.__mro__:
                    if base in (object, BaseEstimator):
                        break
                    if attr_name in base.__dict__ and callable(base.__dict__[attr_name]):
                        return base
                return None

            for _, cls in all_estimators(type_filter=["classifier", "regressor", "cluster"]):
                fit_owner = _find_defining_owner(cls, "fit")
                if fit_owner is not None:
                    _patch_attr(
                        fit_owner,
                        "fit",
                        _wrap_estimator_fit("Scikit-Learn"),
                        f"sklearn.{fit_owner.__module__}.{fit_owner.__name__}.fit",
                    )
                score_owner = _find_defining_owner(cls, "score")
                if score_owner is not None:
                    _patch_attr(
                        score_owner,
                        "score",
                        _wrap_estimator_score,
                        f"sklearn.{score_owner.__module__}.{score_owner.__name__}.score",
                    )

            try:
                from sklearn.pipeline import Pipeline
                _patch_attr(Pipeline, "fit", _wrap_estimator_fit("Scikit-Learn"), "sklearn.pipeline.Pipeline.fit")
                _patch_attr(Pipeline, "score", _wrap_estimator_score, "sklearn.pipeline.Pipeline.score")
            except ImportError:
                pass

            try:
                from sklearn.model_selection import GridSearchCV, RandomizedSearchCV
                _patch_attr(GridSearchCV, "fit", _wrap_estimator_fit("Scikit-Learn"), "sklearn.GridSearchCV.fit")
                _patch_attr(RandomizedSearchCV, "fit", _wrap_estimator_fit("Scikit-Learn"), "sklearn.RandomizedSearchCV.fit")
            except ImportError:
                pass
        except ImportError:
            pass

        # 4. Scikit-learn preprocessing & train_test_split
        try:
            from sklearn import model_selection
            _patch_attr(model_selection, "train_test_split", _wrap_train_test_split, "sklearn.model_selection.train_test_split")

            for mod_path in ("sklearn.preprocessing", "sklearn.impute", "sklearn.decomposition", "sklearn.compose"):
                try:
                    mod = __import__(mod_path, fromlist=["*"])
                    for attr_name in dir(mod):
                        obj = getattr(mod, attr_name, None)
                        if isinstance(obj, type) and "fit_transform" in obj.__dict__:
                            _patch_attr(
                                obj,
                                "fit_transform",
                                _wrap_preprocessing_transform,
                                f"{mod_path}.{attr_name}.fit_transform",
                            )
                except ImportError:
                    pass
        except ImportError:
            pass

        # 5. Scikit-learn metrics
        try:
            from sklearn import metrics as sk_metrics

            metric_hooks = [
                ("accuracy_score", "accuracy"),
                ("f1_score", "f1"),
                ("precision_score", "precision"),
                ("recall_score", "recall"),
                ("roc_auc_score", "roc_auc"),
                ("mean_squared_error", "mse"),
                ("r2_score", "r2"),
                ("log_loss", "loss"),
            ]
            for fn_name, metric_key in metric_hooks:
                _patch_attr(sk_metrics, fn_name, _wrap_metric_fn(metric_key), f"sklearn.metrics.{fn_name}")
            _patch_attr(sk_metrics, "confusion_matrix", _wrap_confusion_matrix_fn, "sklearn.metrics.confusion_matrix")
            _patch_attr(sk_metrics, "roc_curve", _wrap_roc_curve_fn, "sklearn.metrics.roc_curve")
        except ImportError:
            pass

        # 6. XGBoost & LightGBM (optional)
        try:
            xgb = importlib.import_module("xgboost")

            _patch_attr(xgb, "train", _wrap_gbdt_train("XGBoost"), "xgboost.train")
            if hasattr(xgb, "XGBModel"):
                _patch_attr(xgb.XGBModel, "fit", _wrap_estimator_fit("XGBoost"), "xgboost.XGBModel.fit")
        except ImportError:
            pass

        try:
            lgb = importlib.import_module("lightgbm")

            _patch_attr(lgb, "train", _wrap_gbdt_train("LightGBM"), "lightgbm.train")
            if hasattr(lgb, "LGBMModel"):
                _patch_attr(lgb.LGBMModel, "fit", _wrap_estimator_fit("LightGBM"), "lightgbm.LGBMModel.fit")
        except ImportError:
            pass

        # 7. TensorFlow / Keras (optional)
        try:
            tf = importlib.import_module("tensorflow")

            _patch_attr(tf.keras.Model, "fit", _wrap_keras_fit, "tf.keras.Model.fit")
        except Exception:
            try:
                keras = importlib.import_module("keras")
                _patch_attr(keras.Model, "fit", _wrap_keras_fit, "keras.Model.fit")
            except Exception:
                pass

        # 8. PyTorch save hook (optional)
        try:
            torch = importlib.import_module("torch")

            _patch_attr(torch, "save", _wrap_torch_save, "torch.save")
        except ImportError:
            pass

        # 9. HuggingFace Transformers Trainer (optional)
        try:
            transformers_mod = importlib.import_module("transformers")
            Trainer = getattr(transformers_mod, "Trainer", None)
            if Trainer is not None:
                _patch_attr(Trainer, "train", _wrap_hf_train, "transformers.Trainer.train")
        except ImportError:
            pass

        _IS_INSTRUMENTED = True



def unpatch_all():
    global _IS_INSTRUMENTED
    with _PATCH_LOCK:
        if not _IS_INSTRUMENTED:
            return

        for target, attr, orig in reversed(_ORIGINAL_ATTRS):
            try:
                setattr(target, attr, orig)
            except Exception as exc:
                _debug_log(f"Failed restoring {target}.{attr}: {exc}")

        _ORIGINAL_ATTRS.clear()
        _PATCHED_KEYS.clear()
        _IS_INSTRUMENTED = False
