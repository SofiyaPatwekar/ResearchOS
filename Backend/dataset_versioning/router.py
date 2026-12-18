from datetime import datetime, timezone
import json
import shutil
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from core.auth import get_current_user
from core.config import DATASETS_STORAGE_DIR
from core.database import db_delete, db_get, db_get_one, db_patch, db_post, log_activity
from dataset_versioning.comparator import compare_dataset_versions
from dataset_versioning.drift_engine import calculate_pca_drift
from dataset_versioning.hasher import compute_file_sha256
from dataset_versioning.profiler import load_dataframe, profile_dataset
from dataset_versioning.storage import get_dataset_file_path, save_dataset_file

router = APIRouter(prefix="/api/datasets", tags=["Dataset Versioning"])


class DatasetUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    type: Optional[str] = None
    tags: Optional[List[str]] = None


def _parse_tags(raw_tags: Optional[str]) -> List[str]:
    if not raw_tags:
        return []
    raw_str = raw_tags.strip()
    if not raw_str:
        return []
    if raw_str.startswith("["):
        try:
            parsed = json.loads(raw_str)
            if isinstance(parsed, list):
                return [str(t).strip() for t in parsed if str(t).strip()][:12]
        except Exception:
            pass
    return [t.strip() for t in raw_str.split(",") if t.strip()][:12]


def _synthesize_quality_from_version(v: Dict[str, Any], schema: List[Dict[str, Any]], cols_count: int) -> List[Dict[str, Any]]:
    missing_pct = float(v.get("missing_values") or 0.0)
    dup_pct = float(v.get("duplicates") or 0.0)
    empty_cols = sum(1 for c in (schema or []) if isinstance(c, dict) and float(c.get("null_pct") or 0.0) >= 95.0)
    empty_pct = round((empty_cols / cols_count * 100), 2) if cols_count > 0 else 0.0
    completeness = max(0.0, round(100.0 - missing_pct, 1))
    uniqueness = max(0.0, round(100.0 - dup_pct, 1))
    consistency = max(0.0, round(100.0 - empty_pct, 1))
    return [
        {
            "label": "Completeness",
            "metric": "Completeness",
            "score": completeness,
            "status": "Good" if completeness >= 90 else "Review" if completeness >= 75 else "Warning",
            "issues": 0 if missing_pct == 0 else int(round(missing_pct)),
            "detail": "No missing values recorded." if missing_pct == 0 else f"{missing_pct}% missing cells.",
        },
        {
            "label": "Uniqueness",
            "metric": "Uniqueness",
            "score": uniqueness,
            "status": "Good" if uniqueness >= 90 else "Review" if uniqueness >= 75 else "Warning",
            "issues": 0 if dup_pct == 0 else int(round(dup_pct)),
            "detail": "No duplicate rows recorded." if dup_pct == 0 else f"{dup_pct}% duplicate rows.",
        },
        {
            "label": "Schema Consistency",
            "metric": "Schema Consistency",
            "score": consistency,
            "status": "Good" if consistency >= 90 else "Review" if consistency >= 75 else "Warning",
            "issues": empty_cols,
            "detail": (
                f"All {cols_count} columns passed schema checks."
                if empty_cols == 0
                else f"{empty_cols} column(s) mostly empty."
            ),
        },
    ]


@router.get("")
async def list_datasets(user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]
    return await db_get(
        "datasets",
        token,
        {"user_id": f"eq.{user_id}", "order": "updated_at.desc"},
    )


@router.get("/{dataset_id}")
async def get_dataset(dataset_id: str, user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]

    ds = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    if ds.get("project_id"):
        try:
            proj = await db_get_one("projects", token, {"id": f"eq.{ds['project_id']}"})
            if proj:
                ds["project_name"] = proj.get("name")
        except Exception:
            pass

    versions = await db_get(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}", "order": "created_at.desc"},
    )

    current_ver_name = ds.get("current_version", "V1")
    formatted_versions = []
    for idx, v in enumerate(versions):
        ver_status = v.get("status")
        if not ver_status:
            ver_status = "active" if (v.get("version") == current_ver_name or idx == 0) else "archived"
        formatted_versions.append({
            "id": v.get("id"),
            "version": v.get("version"),
            "label": v.get("label") or v.get("version"),
            "status": ver_status,
            "rows": v.get("rows_count", 0),
            "columns": v.get("columns_count", 0),
            "size": v.get("size_str", "0 MB"),
            "qualityScore": v.get("quality_score", 100),
            "missingValues": float(v.get("missing_values") or 0.0),
            "duplicates": float(v.get("duplicates") or 0.0),
            "author": v.get("author") or "You",
            "date": v.get("created_at")[:10] if v.get("created_at") else "Recent",
            "note": v.get("note") or "",
            "storage_path": v.get("storage_path"),
            "has_file": bool(v.get("storage_path")),
            "sha256": v.get("sha256"),
        })

    ds["versions"] = formatted_versions
    ds["tags"] = ds.get("tags") or []

    # Backfill accurate quality breakdown from active file or version summary if empty
    if (not ds.get("quality_breakdown") or len(ds.get("quality_breakdown", [])) == 0) and versions:
        active_ver = next((v for v in versions if v.get("version") == current_ver_name), versions[0])
        reprofiled = None
        if active_ver.get("storage_path"):
            p = get_dataset_file_path(active_ver["storage_path"], user_token=token)
            if p and p.exists():
                try:
                    df_active = load_dataframe(p, p.name)
                    reprofiled = profile_dataset(df_active, p.stat().st_size)
                except Exception:
                    pass
        if reprofiled:
            ds["quality_score"] = reprofiled["quality_score"]
            ds["quality_breakdown"] = reprofiled["quality_breakdown"]
            if not ds.get("column_schema"):
                ds["column_schema"] = reprofiled["column_schema"]
            await db_patch(
                "datasets",
                token,
                {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"},
                {
                    "quality_score": reprofiled["quality_score"],
                    "quality_breakdown": reprofiled["quality_breakdown"],
                    "column_schema": ds["column_schema"],
                },
            )
        else:
            ds["quality_breakdown"] = _synthesize_quality_from_version(
                active_ver,
                ds.get("column_schema") or [],
                int(ds.get("columns_count") or 0),
            )

    # Compute genuine PCA drift & drift_metadata when >= 2 versions exist
    drift_meta: Dict[str, Any] = {}
    if len(versions) >= 2:
        v_curr = versions[0]
        v_ref = versions[1]
        try:
            p_ref = get_dataset_file_path(v_ref.get("storage_path"), user_token=token) if v_ref.get("storage_path") else None
            p_curr = get_dataset_file_path(v_curr.get("storage_path"), user_token=token) if v_curr.get("storage_path") else None
            if p_ref and p_curr:
                df_ref = load_dataframe(p_ref, p_ref.name)
                df_curr = load_dataframe(p_curr, p_curr.name)
                drift_res = calculate_pca_drift(df_ref, df_curr)
                drift_meta = drift_res
                if drift_res.get("status") == "success" and drift_res.get("components"):
                    ds["pca_drift"] = drift_res["components"]
                    await db_patch(
                        "datasets",
                        token,
                        {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"},
                        {"pca_drift": drift_res["components"]},
                    )
            else:
                existing_drift = ds.get("pca_drift") or []
                drift_meta = {
                    "status": "stored_snapshot" if existing_drift else "no_stored_files",
                    "message": (
                        "Showing stored PCA drift metrics."
                        if existing_drift
                        else "PCA drift requires stored files for the two latest versions."
                    ),
                    "components": existing_drift,
                    "max_shift": max((float(c.get("shift", 0)) for c in existing_drift), default=0.0),
                    "reconstruction_mse": None,
                    "drift_detected": any(float(c.get("shift", 0)) > 0.3 for c in existing_drift),
                }
        except Exception as exc:
            print(f"[Dynamic Drift Calculation Error] {exc}")
            drift_meta = {"status": "error", "message": str(exc), "components": ds.get("pca_drift") or []}

    ds["drift_metadata"] = drift_meta
    return ds


@router.patch("/{dataset_id}")
async def update_dataset_metadata(
    dataset_id: str,
    payload: DatasetUpdate,
    user: dict = Depends(get_current_user),
):
    token = user["_token"]
    user_id = user["id"]

    existing = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not existing:
        raise HTTPException(status_code=404, detail="Dataset not found")

    updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if payload.name is not None and payload.name.strip():
        updates["name"] = payload.name.strip()
    if payload.description is not None:
        updates["description"] = payload.description.strip()
    if payload.type is not None:
        updates["type"] = payload.type
    if payload.tags is not None:
        cleaned = []
        seen = set()
        for t in payload.tags:
            val = str(t).strip()
            if val and val.lower() not in seen:
                seen.add(val.lower())
                cleaned.append(val[:40])
        updates["tags"] = cleaned[:15]

    updated = await db_patch("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"}, updates)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update dataset")
    return updated


@router.post("/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    name: str = Form(...),
    description: Optional[str] = Form(""),
    project_id: Optional[str] = Form(None),
    dataset_type: Optional[str] = Form("Tabular"),
    version_label: Optional[str] = Form("V1"),
    version_note: Optional[str] = Form("Initial upload"),
    tags: Optional[str] = Form(""),
    user: dict = Depends(get_current_user),
):
    """Core Dataset Versioning Upload Endpoint."""
    token = user["_token"]
    user_id = user["id"]
    author_name = user.get("user_metadata", {}).get("full_name") or user.get("email", "").split("@")[0] or "You"

    file_bytes = await file.read()
    file_size = len(file_bytes)
    sha256_hash = compute_file_sha256(file_bytes)

    try:
        df = load_dataframe(file_bytes, file.filename or name)
        profile = profile_dataset(df, file_size)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse and profile dataset: {str(e)}")

    ver_str = (version_label or "V1").strip() or "V1"
    parsed_tags = _parse_tags(tags)

    dataset_payload: Dict[str, Any] = {
        "user_id": user_id,
        "name": name,
        "description": description,
        "type": dataset_type,
        "current_version": ver_str,
        "rows_count": profile["rows_count"],
        "columns_count": profile["columns_count"],
        "size_str": profile["size_str"],
        "quality_score": profile["quality_score"],
        "column_schema": profile["column_schema"],
        "quality_breakdown": profile["quality_breakdown"],
        "tags": parsed_tags,
        "sha256": sha256_hash,
    }
    if project_id and project_id != "null" and project_id != "":
        dataset_payload["project_id"] = project_id

    created_ds = await db_post("datasets", token, dataset_payload)
    if not created_ds:
        raise HTTPException(
            status_code=500,
            detail="Failed to save dataset in Supabase. Please ensure supabase_schema.sql has been run in your Supabase SQL Editor.",
        )

    dataset_id = created_ds["id"]

    _, rel_storage_path = save_dataset_file(
        dataset_id, ver_str, file_bytes, file.filename or name, user_token=token
    )

    version_payload = {
        "dataset_id": dataset_id,
        "version": ver_str,
        "label": f"{ver_str} — {version_note}" if version_note else ver_str,
        "rows_count": profile["rows_count"],
        "columns_count": profile["columns_count"],
        "size_str": profile["size_str"],
        "author": author_name,
        "note": version_note,
        "status": "active",
        "missing_values": profile["missing_values_pct"],
        "duplicates": profile["duplicates_pct"],
        "quality_score": profile["quality_score"],
        "storage_path": rel_storage_path,
        "sha256": sha256_hash,
        "column_schema": profile["column_schema"],
        "quality_breakdown": profile["quality_breakdown"],
    }
    created_ver = await db_post("dataset_versions", token, version_payload)
    if not created_ver:
        raise HTTPException(
            status_code=500,
            detail="Failed to record dataset version in Supabase. Please verify the dataset_versions table exists.",
        )

    await log_activity(
        token,
        user_id,
        f"Uploaded dataset {name} ({ver_str}) with {profile['rows_count']} rows",
        icon="ds",
        activity_type="dataset",
    )

    return {
        "status": "success",
        "dataset": created_ds,
        "version": created_ver,
        "profile": profile,
        "sha256": sha256_hash,
    }


@router.post("/{dataset_id}/versions")
async def create_new_version(
    dataset_id: str,
    file: UploadFile = File(...),
    version_label: str = Form(...),
    version_note: Optional[str] = Form(""),
    user: dict = Depends(get_current_user),
):
    """Uploads a new version for an existing dataset, archives prior active versions, and calculates PCA drift."""
    token = user["_token"]
    user_id = user["id"]
    author_name = user.get("user_metadata", {}).get("full_name") or user.get("email", "").split("@")[0] or "You"

    ds = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    ver_str = version_label.strip()
    if not ver_str:
        raise HTTPException(status_code=400, detail="Version label is required")

    prior_versions = await db_get(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}", "order": "created_at.desc"},
    )
    if any((v.get("version") or "").lower() == ver_str.lower() for v in prior_versions):
        raise HTTPException(status_code=409, detail=f"Version '{ver_str}' already exists for this dataset")

    file_bytes = await file.read()
    file_size = len(file_bytes)
    sha256_hash = compute_file_sha256(file_bytes)

    try:
        df = load_dataframe(file_bytes, file.filename or ds["name"])
        profile = profile_dataset(df, file_size)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse and profile dataset: {exc}")

    _, rel_storage_path = save_dataset_file(
        dataset_id, ver_str, file_bytes, file.filename or ds["name"], user_token=token
    )

    # Calculate PCA drift against prior stored version if available
    pca_components: List[Dict[str, Any]] = []
    if prior_versions:
        prev_ver = prior_versions[0]
        if prev_ver.get("storage_path"):
            try:
                prev_path = get_dataset_file_path(prev_ver["storage_path"], user_token=token)
                if prev_path:
                    ref_df = load_dataframe(prev_path, prev_path.name)
                    drift_result = calculate_pca_drift(ref_df, df)
                    if drift_result.get("status") == "success":
                        pca_components = drift_result.get("components", [])
            except Exception as e:
                print(f"[PCA Drift Calculation Error] {e}")

    # Archive previous active versions before inserting the new active version
    await db_patch(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}", "status": "eq.active"},
        {"status": "archived"},
    )

    version_payload = {
        "dataset_id": dataset_id,
        "version": ver_str,
        "label": f"{ver_str} — {version_note}" if version_note else ver_str,
        "rows_count": profile["rows_count"],
        "columns_count": profile["columns_count"],
        "size_str": profile["size_str"],
        "author": author_name,
        "note": version_note,
        "status": "active",
        "missing_values": profile["missing_values_pct"],
        "duplicates": profile["duplicates_pct"],
        "quality_score": profile["quality_score"],
        "storage_path": rel_storage_path,
        "sha256": sha256_hash,
        "column_schema": profile["column_schema"],
        "quality_breakdown": profile["quality_breakdown"],
        "pca_drift": pca_components,
    }
    created_ver = await db_post("dataset_versions", token, version_payload)
    if not created_ver:
        raise HTTPException(
            status_code=500,
            detail="Failed to record dataset version in Supabase. Please verify the dataset_versions table exists.",
        )

    patch_payload: Dict[str, Any] = {
        "current_version": ver_str,
        "rows_count": profile["rows_count"],
        "columns_count": profile["columns_count"],
        "size_str": profile["size_str"],
        "quality_score": profile["quality_score"],
        "column_schema": profile["column_schema"],
        "quality_breakdown": profile["quality_breakdown"],
        "sha256": sha256_hash,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if pca_components:
        patch_payload["pca_drift"] = pca_components

    await db_patch(
        "datasets",
        token,
        {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"},
        patch_payload,
    )

    await log_activity(
        token,
        user_id,
        f"Added version {ver_str} to dataset {ds['name']}",
        icon="ds",
        activity_type="dataset",
    )

    return {
        "status": "success",
        "version": created_ver,
        "profile": profile,
        "sha256": sha256_hash,
    }


@router.post("/{dataset_id}/versions/{version_ref}/restore")
async def restore_dataset_version(
    dataset_id: str,
    version_ref: str,
    user: dict = Depends(get_current_user),
):
    """Restores a prior version as the active dataset snapshot."""
    token = user["_token"]
    user_id = user["id"]

    ds = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    versions = await db_get(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}", "order": "created_at.desc"},
    )
    target = next(
        (v for v in versions if str(v.get("id")) == version_ref or str(v.get("version")) == version_ref),
        None,
    )
    if not target:
        raise HTTPException(status_code=404, detail=f"Version '{version_ref}' not found")

    await db_patch(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}"},
        {"status": "archived"},
    )
    await db_patch(
        "dataset_versions",
        token,
        {"id": f"eq.{target['id']}"},
        {"status": "active"},
    )

    reprofiled = None
    if target.get("storage_path"):
        file_path = get_dataset_file_path(target["storage_path"], user_token=token)
        if file_path and file_path.exists():
            try:
                df = load_dataframe(file_path, file_path.name)
                reprofiled = profile_dataset(df, file_path.stat().st_size)
            except Exception:
                pass

    ds_updates: Dict[str, Any] = {
        "current_version": target.get("version", "V1"),
        "rows_count": reprofiled["rows_count"] if reprofiled else target.get("rows_count", 0),
        "columns_count": reprofiled["columns_count"] if reprofiled else target.get("columns_count", 0),
        "size_str": reprofiled["size_str"] if reprofiled else target.get("size_str", "0 MB"),
        "quality_score": reprofiled["quality_score"] if reprofiled else target.get("quality_score", 100),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if reprofiled:
        ds_updates["column_schema"] = reprofiled["column_schema"]
        ds_updates["quality_breakdown"] = reprofiled["quality_breakdown"]
    elif target.get("column_schema"):
        ds_updates["column_schema"] = target["column_schema"]
    if target.get("quality_breakdown"):
        ds_updates["quality_breakdown"] = target["quality_breakdown"]
    if target.get("sha256"):
        ds_updates["sha256"] = target["sha256"]

    await db_patch("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"}, ds_updates)

    await log_activity(
        token,
        user_id,
        f"Restored {ds['name']} to version {target.get('version')}",
        icon="ds",
        activity_type="dataset",
    )
    return {"status": "restored", "version": target.get("version")}


@router.get("/{dataset_id}/compare")
async def compare_versions(
    dataset_id: str,
    base: Optional[str] = Query(None, description="Base version id or label (e.g. V1)"),
    target: Optional[str] = Query(None, description="Target version id or label (e.g. V2)"),
    user: dict = Depends(get_current_user),
):
    """Compares two dataset versions with full user-scoped file access, schema diff, and PCA drift."""
    token = user["_token"]
    user_id = user["id"]

    ds = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    versions = await db_get(
        "dataset_versions",
        token,
        {"dataset_id": f"eq.{dataset_id}", "order": "created_at.asc"},
    )
    if not versions:
        raise HTTPException(status_code=400, detail="No versions available for comparison")

    base_ver = next((v for v in versions if v.get("id") == base or v.get("version") == base), None) if base else None
    if not base_ver:
        base_ver = versions[0]

    target_ver = next((v for v in versions if v.get("id") == target or v.get("version") == target), None) if target else None
    if not target_ver:
        target_ver = versions[-1]

    comparison = compare_dataset_versions(
        base_ver,
        target_ver,
        user_token=token,
        dataset_schema=ds.get("column_schema"),
        dataset_pca_drift=ds.get("pca_drift"),
    )
    comparison["dataset_id"] = dataset_id
    comparison["dataset_name"] = ds["name"]
    return comparison


@router.get("/{dataset_id}/export")
async def export_dataset_profile(
    dataset_id: str,
    user: dict = Depends(get_current_user),
):
    """Exports full dataset profile, versions, quality dimensions, schema, and drift as JSON."""
    ds_payload = await get_dataset(dataset_id, user)
    safe_name = (ds_payload.get("name") or "dataset").replace(" ", "_")
    return JSONResponse(
        content=ds_payload,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_profile.json"'},
    )


@router.get("/{dataset_id}/download")
async def download_dataset_endpoint(
    dataset_id: str,
    version: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    token = user["_token"]
    user_id = user["id"]
    ds = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    params = {"dataset_id": f"eq.{dataset_id}", "order": "created_at.desc"}
    if version:
        params["version"] = f"eq.{version}"
    ver = await db_get_one("dataset_versions", token, params)
    if not ver or not ver.get("storage_path"):
        raise HTTPException(
            status_code=404,
            detail="No raw file stored for this version (captured as metadata-only via SDK). Upload a file version or enable dataset upload consent to download raw data.",
        )

    file_path = get_dataset_file_path(ver["storage_path"], user_token=token)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail="File could not be retrieved from storage")

    clean_name = ds["name"].replace(" ", "_")
    ver_tag = ver.get("version", "V1")
    filename = f"{clean_name}_{ver_tag}{file_path.suffix}"
    return FileResponse(path=file_path, filename=filename, media_type="application/octet-stream")


@router.delete("/{dataset_id}")
async def delete_dataset_endpoint(dataset_id: str, user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]

    ds = await db_get_one("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    ds_cache_dir = DATASETS_STORAGE_DIR / dataset_id
    if ds_cache_dir.exists():
        shutil.rmtree(ds_cache_dir, ignore_errors=True)

    ds_node_id = f"node-ds-{dataset_id[:8]}"
    await db_delete("lineage_edges", token, {"from_node": f"eq.{ds_node_id}", "user_id": f"eq.{user_id}"})
    await db_delete("lineage_nodes", token, {"node_id": f"eq.{ds_node_id}", "user_id": f"eq.{user_id}"})

    deleted = await db_delete("datasets", token, {"id": f"eq.{dataset_id}", "user_id": f"eq.{user_id}"})
    if not deleted:
        raise HTTPException(status_code=500, detail="Failed to delete dataset")

    await log_activity(
        token,
        user_id,
        f"Deleted dataset {ds.get('name', dataset_id[:8])}",
        icon="ds",
        activity_type="dataset",
    )
    return {"status": "deleted", "id": dataset_id}
