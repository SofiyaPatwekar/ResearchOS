import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from core.database import db_delete, db_get, db_get_one, db_patch, db_post, log_activity
from dataset_versioning.drift_engine import calculate_pca_drift
from dataset_versioning.hasher import compute_file_sha256
from dataset_versioning.profiler import format_size, load_dataframe, profile_dataset
from dataset_versioning.storage import get_dataset_file_path, save_dataset_file


def _is_valid_uuid(val: Optional[str]) -> bool:
    if not val:
        return False
    try:
        uuid.UUID(str(val))
        return True
    except (ValueError, TypeError):
        return False


async def _resolve_project_id(
    token: str,
    user_id: str,
    raw_project: Optional[str],
) -> Optional[str]:
    """Resolves a UUID or project name/code into a valid `public.projects.id` UUID."""
    if not raw_project or raw_project in ("null", "None", ""):
        return None

    if _is_valid_uuid(raw_project):
        existing = await db_get_one(
            "projects",
            token,
            {"id": f"eq.{raw_project}", "user_id": f"eq.{user_id}"},
        )
        return existing["id"] if existing else None

    # Look up by name or project_code
    by_name = await db_get_one(
        "projects",
        token,
        {"name": f"eq.{raw_project}", "user_id": f"eq.{user_id}"},
    )
    if by_name:
        return by_name["id"]

    by_code = await db_get_one(
        "projects",
        token,
        {"project_code": f"eq.{raw_project}", "user_id": f"eq.{user_id}"},
    )
    if by_code:
        return by_code["id"]

    # Auto-create project so named SDK project_id never crashes UUID FK constraints
    created = await db_post(
        "projects",
        token,
        {
            "user_id": user_id,
            "name": str(raw_project)[:255],
            "description": "Auto-created from ResearchOS Tracking SDK",
            "status": "active",
            "visibility": "team",
        },
    )
    return created["id"] if created else None


async def _ensure_lineage_node(
    token: str,
    user_id: str,
    node_id: str,
    node_type: str,
    label: str,
    sublabel: str,
    pos_x: float,
    pos_y: float,
    status: str = "active",
    metadata: Optional[Dict[str, Any]] = None,
):
    existing = await db_get_one(
        "lineage_nodes",
        token,
        {"user_id": f"eq.{user_id}", "node_id": f"eq.{node_id}"},
    )
    if existing:
        await db_patch(
            "lineage_nodes",
            token,
            {"id": f"eq.{existing['id']}", "user_id": f"eq.{user_id}"},
            {
                "label": label,
                "sublabel": sublabel,
                "status": status,
                "metadata": metadata or existing.get("metadata") or {},
            },
        )
        return

    await db_post(
        "lineage_nodes",
        token,
        {
            "user_id": user_id,
            "node_id": node_id,
            "node_type": node_type,
            "label": label,
            "sublabel": sublabel,
            "pos_x": pos_x,
            "pos_y": pos_y,
            "status": status,
            "metadata": metadata or {},
        },
    )


async def _ensure_lineage_edge(
    token: str,
    user_id: str,
    from_node: str,
    to_node: str,
    label: str,
):
    existing = await db_get_one(
        "lineage_edges",
        token,
        {
            "user_id": f"eq.{user_id}",
            "from_node": f"eq.{from_node}",
            "to_node": f"eq.{to_node}",
            "label": f"eq.{label}",
        },
    )
    if existing:
        return
    await db_post(
        "lineage_edges",
        token,
        {
            "user_id": user_id,
            "from_node": from_node,
            "to_node": to_node,
            "label": label,
        },
    )


def _next_version_label(versions: List[Dict[str, Any]]) -> str:
    nums: List[int] = []
    for v in versions:
        ver = str(v.get("version") or "").strip().upper()
        if ver.startswith("V") and ver[1:].isdigit():
            nums.append(int(ver[1:]))
    return f"V{(max(nums) + 1) if nums else len(versions) + 1}"


async def _upsert_dataset_from_sdk(
    token: str,
    user_id: str,
    project_id: Optional[str],
    ds_item: Dict[str, Any],
    sha: str,
) -> Tuple[str, str, str]:
    """
    Deduplicates by SHA-256 first, then by name (creating a new version when SHA changes).
    Returns `(dataset_id, version_label, action_taken)`.
    """
    ds_name = ds_item.get("name") or "Dataset"
    rows = int(ds_item.get("rows_count") or 0)
    cols = int(ds_item.get("columns_count") or 0)
    size_bytes = int(ds_item.get("size_bytes") or 0)
    size_str = ds_item.get("size_str") or format_size(size_bytes)
    col_names = ds_item.get("columns") or []
    dtypes = ds_item.get("dtypes") or {}
    col_schema = ds_item.get("column_schema") or [
        {"name": str(c), "type": dtypes.get(str(c), "Unknown"), "null_pct": 0.0, "unique_count": 0}
        for c in col_names
    ]
    quality_score = int(ds_item.get("quality_score") or 100)
    quality_breakdown = ds_item.get("quality_breakdown") or []
    missing_pct = float(ds_item.get("missing_values_pct") or 0.0)
    duplicates_pct = float(ds_item.get("duplicates_pct") or 0.0)

    # 1. Exact SHA-256 match on datasets
    if sha:
        sha_ds = await db_get_one(
            "datasets",
            token,
            {"user_id": f"eq.{user_id}", "sha256": f"eq.{sha}"},
        )
        if sha_ds:
            return sha_ds["id"], sha_ds.get("current_version", "V1"), "matched_sha256"

        # Also check dataset_versions for this user's datasets
        user_datasets = await db_get("datasets", token, {"user_id": f"eq.{user_id}"})
        for uds in user_datasets:
            ver_match = await db_get_one(
                "dataset_versions",
                token,
                {"dataset_id": f"eq.{uds['id']}", "sha256": f"eq.{sha}"},
            )
            if ver_match:
                return uds["id"], ver_match.get("version", "V1"), "matched_version_sha256"

    # 2. Name match -> create new version if hash changed
    existing_ds = await db_get_one(
        "datasets",
        token,
        {"name": f"eq.{ds_name}", "user_id": f"eq.{user_id}"},
    )
    if existing_ds:
        ds_id = existing_ds["id"]
        versions = await db_get(
            "dataset_versions",
            token,
            {"dataset_id": f"eq.{ds_id}", "order": "created_at.desc"},
        )
        if sha and any(v.get("sha256") == sha for v in versions):
            matched = next(v for v in versions if v.get("sha256") == sha)
            return ds_id, matched.get("version", "V1"), "matched_version_sha256"

        if not sha and versions:
            return ds_id, existing_ds.get("current_version", "V1"), "loaded_existing"

        next_ver = _next_version_label(versions)
        await db_patch(
            "dataset_versions",
            token,
            {"dataset_id": f"eq.{ds_id}", "status": "eq.active"},
            {"status": "archived"},
        )
        await db_post(
            "dataset_versions",
            token,
            {
                "dataset_id": ds_id,
                "version": next_ver,
                "label": f"{next_ver} — Captured via Tracking SDK",
                "rows_count": rows,
                "columns_count": cols,
                "size_str": size_str,
                "author": "Tracking SDK",
                "note": f"New fingerprint detected ({sha[:8]})" if sha else "Captured by SDK",
                "status": "active",
                "missing_values": missing_pct,
                "duplicates": duplicates_pct,
                "quality_score": quality_score,
                "sha256": sha or None,
                "column_schema": col_schema,
                "quality_breakdown": quality_breakdown,
            },
        )
        patch_ds: Dict[str, Any] = {
            "current_version": next_ver,
            "rows_count": rows,
            "columns_count": cols,
            "size_str": size_str,
            "quality_score": quality_score,
            "quality_breakdown": quality_breakdown,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if sha:
            patch_ds["sha256"] = sha
        if col_schema:
            patch_ds["column_schema"] = col_schema
        await db_patch("datasets", token, {"id": f"eq.{ds_id}", "user_id": f"eq.{user_id}"}, patch_ds)
        return ds_id, next_ver, "new_version"

    # 3. Brand new dataset
    ds_data: Dict[str, Any] = {
        "user_id": user_id,
        "name": ds_name,
        "description": f"Captured via Tracking SDK from {ds_item.get('path', '')}",
        "type": "Tabular",
        "current_version": "V1",
        "rows_count": rows,
        "columns_count": cols,
        "size_str": size_str,
        "quality_score": quality_score,
        "quality_breakdown": quality_breakdown,
        "column_schema": col_schema,
    }
    if sha:
        ds_data["sha256"] = sha
    if project_id:
        ds_data["project_id"] = project_id

    created = await db_post("datasets", token, ds_data, raise_on_error=True)
    if not created:
        raise RuntimeError("Failed to create dataset record in Supabase")
    target_ds_id = created["id"]
    await db_post(
        "dataset_versions",
        token,
        {
            "dataset_id": target_ds_id,
            "version": "V1",
            "label": "V1 — Initial SDK Capture",
            "rows_count": rows,
            "columns_count": cols,
            "size_str": size_str,
            "author": "Tracking SDK",
            "note": f"Path: {ds_item.get('path', '')}",
            "status": "active",
            "missing_values": missing_pct,
            "duplicates": duplicates_pct,
            "quality_score": quality_score,
            "sha256": sha or None,
            "column_schema": col_schema,
            "quality_breakdown": quality_breakdown,
        },
    )
    return target_ds_id, "V1", "created"


def _normalize_sdk_hyperparams(hyperparams: Dict[str, Any]) -> List[Dict[str, Any]]:
    formatted: List[Dict[str, Any]] = []
    for k, v in list(hyperparams.items())[:15]:
        hp_type = "bool" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "string"
        formatted.append({"name": str(k), "value": v, "type": hp_type})
    return formatted


async def process_tracking_batch(
    token: str,
    user_id: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Ingests a confirmed tracking batch:
    - Resolves project UUID safely
    - Deduplicates/versions datasets by SHA-256
    - Records preprocessing steps, experiments, metrics, and environment
    - Builds deduplicated positioned lineage nodes & edges
    - Updates tracking_sessions logs & consent state
    """
    session_id = payload.get("session_id") or f"ros-sdk-{uuid.uuid4().hex[:8]}"
    project_id = await _resolve_project_id(token, user_id, payload.get("project_id"))
    consent = payload.get("consent") or {}
    environment = payload.get("environment") or {}
    datasets = payload.get("datasets") or []
    experiments = payload.get("experiments") or []
    preprocessing = payload.get("preprocessing") or []

    log_metadata = consent.get("log_metadata", True)
    sync_lineage = consent.get("sync_lineage", True)
    log_hashes = consent.get("log_version_hashes", True)

    # 1. Ensure tracking session exists
    session = await db_get_one(
        "tracking_sessions",
        token,
        {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
    )
    current_logs: List[Dict[str, Any]] = list(session.get("logs") or []) if session else []
    now_hms = datetime.now(timezone.utc).strftime("%H:%M:%S")

    created_datasets: List[str] = []
    ds_ref_map: Dict[str, Tuple[str, str, str]] = {}  # sha/name -> (ds_id, version, ds_name)
    created_experiments: List[str] = []
    prep_node_ids: List[str] = []

    # 2. Process Datasets
    for idx, ds_item in enumerate(datasets):
        ds_name = ds_item.get("name") or "Dataset"
        sha = (ds_item.get("sha256") or "") if log_hashes else ""
        rows = int(ds_item.get("rows_count") or 0)
        cols = int(ds_item.get("columns_count") or 0)

        target_ds_id, ver_label, action = await _upsert_dataset_from_sdk(
            token, user_id, project_id, ds_item, sha
        )
        created_datasets.append(target_ds_id)
        if sha:
            ds_ref_map[sha] = (target_ds_id, ver_label, ds_name)
        ds_ref_map[ds_name] = (target_ds_id, ver_label, ds_name)

        current_logs.append({
            "type": "dataset",
            "time": now_hms,
            "name": ds_name,
            "version": ver_label,
            "action": action,
            "title": f"Loaded dataset: {ds_name} ({ver_label})",
            "desc": (
                f"Path: {ds_item.get('path', '')} · {rows} rows × {cols} cols"
                + (f" · SHA-256: {sha[:8]}..." if sha else "")
            ),
        })

        if sync_lineage:
            ds_node_id = f"node-ds-{target_ds_id[:8]}"
            ver_node_id = f"node-dsv-{target_ds_id[:8]}-{ver_label.lower()}"
            y_pos = 140.0 + (idx * 160.0)
            await _ensure_lineage_node(
                token,
                user_id,
                node_id=ds_node_id,
                node_type="dataset",
                label=ds_name,
                sublabel=f"{rows} rows · {cols} cols",
                pos_x=120.0,
                pos_y=y_pos,
                metadata={"sha256": sha, "dataset_id": target_ds_id},
            )
            await _ensure_lineage_node(
                token,
                user_id,
                node_id=ver_node_id,
                node_type="dataset_version",
                label=f"{ds_name} {ver_label}",
                sublabel=f"{rows} rows · {action}",
                pos_x=360.0,
                pos_y=y_pos,
                metadata={"sha256": sha, "dataset_id": target_ds_id, "version": ver_label},
            )
            await _ensure_lineage_edge(token, user_id, ds_node_id, ver_node_id, "GENERATED")

    # 3. Process Preprocessing Steps
    if log_metadata:
        for idx, prep in enumerate(preprocessing):
            step_name = prep.get("step_name") or "Transform"
            dur_ms = prep.get("duration_ms") or 0
            current_logs.append({
                "type": "preprocessing",
                "time": now_hms,
                "name": step_name,
                "action": f"{dur_ms}ms",
                "title": f"Preprocessing: {step_name}",
                "desc": f"Module: {prep.get('module', 'sklearn')} · {dur_ms}ms",
            })
            if sync_lineage:
                prep_node_id = f"node-tr-{session_id[-6:]}-{idx}"
                prep_node_ids.append(prep_node_id)
                await _ensure_lineage_node(
                    token,
                    user_id,
                    node_id=prep_node_id,
                    node_type="transformation",
                    label=step_name,
                    sublabel=f"{dur_ms}ms",
                    pos_x=988.0,
                    pos_y=140.0 + (idx * 130.0),
                    metadata={"params": prep.get("params") or {}},
                )
                if created_datasets:
                    first_id = created_datasets[0]
                    first_ver = next(iter(ds_ref_map.values()))[1] if ds_ref_map else "V1"
                    await _ensure_lineage_edge(
                        token,
                        user_id,
                        f"node-dsv-{first_id[:8]}-{first_ver.lower()}",
                        prep_node_id,
                        "USED_IN",
                    )

    # 4. Process Experiments & Models
    if log_metadata:
        for idx, exp_item in enumerate(experiments):
            model_name = exp_item.get("model_name") or "Estimator"
            exp_name = exp_item.get("name") or f"{model_name} Run"
            framework = exp_item.get("framework") or "Scikit-Learn"
            duration_str = exp_item.get("duration_str") or "0s"
            hyperparams = exp_item.get("hyperparams") or {}
            metrics = exp_item.get("metrics") or {}
            metrics_history = exp_item.get("metrics_history") or []
            sample_size = exp_item.get("sample_size") or 0
            exp_status = exp_item.get("status") or "completed"

            # Resolve linked datasets from dataset_refs
            linked_ds_ids: List[Tuple[str, str]] = []
            for ref in exp_item.get("dataset_refs") or []:
                if ref in ds_ref_map:
                    ds_id, ver_label, _ = ds_ref_map[ref]
                    if (ds_id, ver_label) not in linked_ds_ids:
                        linked_ds_ids.append((ds_id, ver_label))
            if not linked_ds_ids and created_datasets:
                first_ver = next(iter(ds_ref_map.values()))[1] if ds_ref_map else "V1"
                linked_ds_ids.append((created_datasets[0], first_ver))

            primary_ds_id, primary_ds_ver = linked_ds_ids[0] if linked_ds_ids else (None, "V1")

            formatted_hp = _normalize_sdk_hyperparams(hyperparams)
            if environment.get("python_version"):
                formatted_hp.append({
                    "name": "python_version",
                    "value": str(environment["python_version"]),
                    "type": "env",
                })

            exp_data: Dict[str, Any] = {
                "user_id": user_id,
                "name": exp_name,
                "model": model_name,
                "model_family": exp_item.get("model_family") or framework,
                "framework": framework,
                "dataset_version": exp_item.get("dataset_version") or primary_ds_ver,
                "status": exp_status,
                "execution_time": duration_str,
                "gpu": environment.get("accelerator") or "CPU",
                "hyperparams": formatted_hp,
                "metrics_history": metrics_history,
                "roc_curve": exp_item.get("roc_curve") or [],
                "confusion_matrix": exp_item.get("confusion_matrix") or [],
                "confusion_labels": exp_item.get("confusion_labels") or [],
            }
            for m_key in ("accuracy", "precision", "recall", "f1", "loss", "auc"):
                m_val = metrics.get(m_key) if metrics.get(m_key) is not None else exp_item.get(m_key)
                if m_key == "auc" and m_val is None:
                    m_val = metrics.get("roc_auc") if metrics.get("roc_auc") is not None else exp_item.get("roc_auc")
                if m_val is not None:
                    exp_data[m_key] = m_val
            if "epochs" in hyperparams:
                try:
                    exp_data["epochs"] = int(hyperparams["epochs"])
                except Exception:
                    pass
            if primary_ds_id:
                exp_data["dataset_id"] = primary_ds_id
            if project_id:
                exp_data["project_id"] = project_id

            created_exp = await db_post("experiments", token, exp_data, raise_on_error=True)
            if not created_exp:
                raise RuntimeError("Failed to create experiment record in Supabase")
            exp_id = created_exp["id"]
            created_experiments.append(exp_id)

            acc_val = metrics.get("accuracy")
            current_logs.append({
                "type": "experiment",
                "time": now_hms,
                "name": exp_name,
                "model": model_name,
                "accuracy": acc_val,
                "status": exp_status,
                "title": f"Experiment: {exp_name}",
                "desc": f"{framework} · {duration_str}" + (f" · Acc: {acc_val}%" if acc_val is not None else ""),
            })
            current_logs.append({
                "type": "model",
                "time": now_hms,
                "name": model_name,
                "epochs": exp_data.get("epochs"),
                "size": f"{hyperparams.get('checkpoint_size_mb')} MB" if hyperparams.get("checkpoint_size_mb") else "In-Memory",
                "title": f"Trained model: {model_name}",
                "desc": f"Duration: {duration_str} · Sample size: {sample_size} · Params: {len(hyperparams)}",
            })

            if sync_lineage:
                exp_node_id = f"node-exp-{exp_id[:8]}"
                model_node_id = f"node-mdl-{exp_id[:8]}"
                y_pos = 140.0 + (idx * 160.0)
                await _ensure_lineage_node(
                    token,
                    user_id,
                    node_id=exp_node_id,
                    node_type="experiment",
                    label=exp_name,
                    sublabel=f"{model_name} · {duration_str}",
                    pos_x=1916.0,
                    pos_y=y_pos,
                    status=exp_status,
                    metadata={"experiment_id": exp_id, **metrics},
                )
                await _ensure_lineage_node(
                    token,
                    user_id,
                    node_id=model_node_id,
                    node_type="model",
                    label=model_name,
                    sublabel=(f"Acc {acc_val}%" if acc_val is not None else duration_str),
                    pos_x=2148.0,
                    pos_y=y_pos,
                    status=exp_status,
                    metadata={"experiment_id": exp_id, "framework": framework, **metrics},
                )
                await _ensure_lineage_edge(token, user_id, exp_node_id, model_node_id, "GENERATED")

                if prep_node_ids:
                    await _ensure_lineage_edge(token, user_id, prep_node_ids[-1], exp_node_id, "USED_IN")
                else:
                    for ds_id, ver_label in linked_ds_ids:
                        await _ensure_lineage_edge(
                            token,
                            user_id,
                            f"node-dsv-{ds_id[:8]}-{ver_label.lower()}",
                            exp_node_id,
                            "TRAINS",
                        )

    # 5. Save/Update Session Record
    total_events = len(current_logs)
    now_iso = datetime.now(timezone.utc).isoformat()
    if session:
        await db_patch(
            "tracking_sessions",
            token,
            {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
            {
                "events_count": total_events,
                "logs": current_logs,
                "consent": consent,
                "environment": environment,
                "last_ping": now_iso,
            },
            raise_on_error=True,
        )
    else:
        await db_post(
            "tracking_sessions",
            token,
            {
                "user_id": user_id,
                "session_token": session_id,
                "project_id": project_id,
                "client_name": "Python SDK",
                "client_version": "1.0.0",
                "status": "active",
                "events_count": total_events,
                "logs": current_logs,
                "consent": consent,
                "environment": environment,
                "last_ping": now_iso,
            },
            raise_on_error=True,
        )

    if datasets or experiments or preprocessing:
        await log_activity(
            token,
            user_id,
            f"Tracking SDK synced session {session_id} ({len(datasets)} datasets, {len(experiments)} models)",
            icon="lin",
            activity_type="tracking",
        )

    return {
        "status": "success",
        "session_id": session_id,
        "project_id": project_id,
        "synced_datasets": len(created_datasets),
        "synced_experiments": len(created_experiments),
        "synced_preprocessing": len(preprocessing),
        "events_count": total_events,
    }


async def ingest_sdk_dataset_file(
    token: str,
    user_id: str,
    file_bytes: bytes,
    filename: str,
    dataset_name: str,
    session_id: Optional[str] = None,
    project_id: Optional[str] = None,
    expected_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stores, profiles, and runs PCA drift for a dataset file explicitly consented for upload by the SDK.
    """
    actual_sha = compute_file_sha256(file_bytes)
    if expected_sha256 and expected_sha256 != actual_sha:
        raise ValueError("Uploaded file SHA-256 mismatch")

    resolved_project = await _resolve_project_id(token, user_id, project_id)
    df = load_dataframe(file_bytes, filename)
    profile = profile_dataset(df, len(file_bytes))

    # Locate existing dataset by SHA-256 or name
    existing_ds = await db_get_one(
        "datasets",
        token,
        {"user_id": f"eq.{user_id}", "sha256": f"eq.{actual_sha}"},
    )
    if not existing_ds:
        existing_ds = await db_get_one(
            "datasets",
            token,
            {"user_id": f"eq.{user_id}", "name": f"eq.{dataset_name}"},
        )

    if not existing_ds:
        ds_payload: Dict[str, Any] = {
            "user_id": user_id,
            "name": dataset_name,
            "description": f"Uploaded via Tracking SDK ({session_id or 'cli'})",
            "type": "Tabular",
            "current_version": "V1",
            "rows_count": profile["rows_count"],
            "columns_count": profile["columns_count"],
            "size_str": profile["size_str"],
            "quality_score": profile["quality_score"],
            "column_schema": profile["column_schema"],
            "quality_breakdown": profile["quality_breakdown"],
            "sha256": actual_sha,
        }
        if resolved_project:
            ds_payload["project_id"] = resolved_project
        existing_ds = await db_post("datasets", token, ds_payload, raise_on_error=True)
        if not existing_ds:
            raise RuntimeError("Failed to create dataset record in Supabase")

    dataset_id = existing_ds["id"]
    versions = await db_get(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}", "order": "created_at.desc"},
    )
    matching_ver = next((v for v in versions if v.get("sha256") == actual_sha), None)

    if matching_ver and matching_ver.get("storage_path"):
        return {
            "status": "already_stored",
            "dataset_id": dataset_id,
            "version": matching_ver.get("version"),
            "sha256": actual_sha,
        }

    version_label = matching_ver["version"] if matching_ver else (
        "V1" if not versions else _next_version_label(versions)
    )
    _, storage_path = save_dataset_file(dataset_id, version_label, file_bytes, filename, user_token=token)

    if matching_ver:
        await db_patch(
            "dataset_versions",
            token,
            {"id": f"eq.{matching_ver['id']}"},
            {
                "storage_path": storage_path,
                "quality_score": profile["quality_score"],
                "missing_values": profile["missing_values_pct"],
                "duplicates": profile["duplicates_pct"],
                "column_schema": profile["column_schema"],
                "quality_breakdown": profile["quality_breakdown"],
            },
        )
    else:
        await db_patch(
            "dataset_versions",
            token,
            {"dataset_id": f"eq.{dataset_id}", "status": "eq.active"},
            {"status": "archived"},
        )
        await db_post(
            "dataset_versions",
            token,
            {
                "dataset_id": dataset_id,
                "version": version_label,
                "label": f"{version_label} — SDK Upload",
                "rows_count": profile["rows_count"],
                "columns_count": profile["columns_count"],
                "size_str": profile["size_str"],
                "author": "Tracking SDK",
                "status": "active",
                "missing_values": profile["missing_values_pct"],
                "duplicates": profile["duplicates_pct"],
                "quality_score": profile["quality_score"],
                "storage_path": storage_path,
                "sha256": actual_sha,
                "column_schema": profile["column_schema"],
            },
        )

    # Calculate PCA drift against prior stored version if present
    pca_components = []
    older_with_file = [v for v in versions if v.get("storage_path") and v.get("sha256") != actual_sha]
    if older_with_file:
        try:
            prev_path = get_dataset_file_path(older_with_file[0]["storage_path"], user_token=token)
            if prev_path:
                ref_df = load_dataframe(prev_path)
                drift = calculate_pca_drift(ref_df, df)
                if drift.get("status") == "success":
                    pca_components = drift.get("components", [])
        except Exception:
            pass

    ds_update: Dict[str, Any] = {
        "current_version": version_label,
        "rows_count": profile["rows_count"],
        "columns_count": profile["columns_count"],
        "size_str": profile["size_str"],
        "quality_score": profile["quality_score"],
        "column_schema": profile["column_schema"],
        "quality_breakdown": profile["quality_breakdown"],
        "sha256": actual_sha,
    }
    if pca_components:
        ds_update["pca_drift"] = pca_components
    await db_patch("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"}, ds_update)

    return {
        "status": "uploaded",
        "dataset_id": dataset_id,
        "version": version_label,
        "storage_path": storage_path,
        "sha256": actual_sha,
        "pca_drift_computed": bool(pca_components),
    }


async def delete_tracking_session(token: str, user_id: str, session_id: str) -> bool:
    return await db_delete(
        "tracking_sessions",
        token,
        {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
    )
