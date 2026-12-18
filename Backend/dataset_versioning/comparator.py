from typing import Any, Dict, List, Optional
import pandas as pd
from dataset_versioning.storage import get_dataset_file_path
from dataset_versioning.profiler import load_dataframe, profile_dataset
from dataset_versioning.drift_engine import calculate_pca_drift


def _schema_from_df(df: Optional[pd.DataFrame]) -> List[Dict[str, Any]]:
    if df is None:
        return []
    return profile_dataset(df).get("column_schema", [])


def compare_dataset_versions(
    base_version: Dict[str, Any],
    head_version: Dict[str, Any],
    base_df: Optional[pd.DataFrame] = None,
    head_df: Optional[pd.DataFrame] = None,
    user_token: Optional[str] = None,
    dataset_schema: Optional[List[Dict[str, Any]]] = None,
    dataset_pca_drift: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Compares two dataset versions and returns diff metrics, schema deltas, type changes, and PCA drift.
    """
    # 1. Load DataFrames from storage if not provided
    if base_df is None and base_version.get("storage_path"):
        b_path = get_dataset_file_path(base_version["storage_path"], user_token=user_token)
        if b_path:
            try:
                base_df = load_dataframe(b_path, b_path.name)
            except Exception:
                pass

    if head_df is None and head_version.get("storage_path"):
        h_path = get_dataset_file_path(head_version["storage_path"], user_token=user_token)
        if h_path:
            try:
                head_df = load_dataframe(h_path, h_path.name)
            except Exception:
                pass

    # 2. Basic Dimension Diffs
    base_rows = int(base_version.get("rows_count") or (len(base_df) if base_df is not None else 0))
    head_rows = int(head_version.get("rows_count") or (len(head_df) if head_df is not None else 0))
    row_diff = head_rows - base_rows

    base_cols = int(base_version.get("columns_count") or (len(base_df.columns) if base_df is not None else 0))
    head_cols = int(head_version.get("columns_count") or (len(head_df.columns) if head_df is not None else 0))
    col_diff = head_cols - base_cols

    base_quality = int(base_version.get("quality_score") or 100)
    head_quality = int(head_version.get("quality_score") or 100)
    quality_diff = head_quality - base_quality

    base_missing = float(base_version.get("missing_values") or 0.0)
    head_missing = float(head_version.get("missing_values") or 0.0)
    missing_diff = round(head_missing - base_missing, 2)

    base_dup = float(base_version.get("duplicates") or 0.0)
    head_dup = float(head_version.get("duplicates") or 0.0)
    dup_diff = round(head_dup - base_dup, 2)

    # 3. Schema Diffs (Added, Removed, Type Changes)
    base_schema = base_version.get("column_schema") or _schema_from_df(base_df)
    head_schema = head_version.get("column_schema") or _schema_from_df(head_df) or dataset_schema or []

    base_col_names = {c.get("name") for c in base_schema if isinstance(c, dict) and c.get("name")}
    head_col_names = {c.get("name") for c in head_schema if isinstance(c, dict) and c.get("name")}

    if not base_col_names and base_df is not None:
        base_col_names = {str(c) for c in base_df.columns}
    if not head_col_names and head_df is not None:
        head_col_names = {str(c) for c in head_df.columns}

    added_cols = sorted(list(head_col_names - base_col_names))
    removed_cols = sorted(list(base_col_names - head_col_names))

    type_changes = []
    base_types = {c.get("name"): c.get("type") for c in base_schema if isinstance(c, dict) and c.get("name")}
    head_types = {c.get("name"): c.get("type") for c in head_schema if isinstance(c, dict) and c.get("name")}
    common_cols = base_col_names.intersection(head_col_names)

    for col in sorted(list(common_cols)):
        b_type = base_types.get(col)
        h_type = head_types.get(col)
        if b_type and h_type and b_type != h_type:
            type_changes.append({
                "column": col,
                "base_type": b_type,
                "head_type": h_type,
            })

    # 4. PCA Drift Analysis (only genuine computed drift or stored drift)
    pca_drift_items: List[Dict[str, Any]] = []
    drift_metadata: Dict[str, Any] = {}

    if base_df is not None and head_df is not None:
        drift_res = calculate_pca_drift(base_df, head_df)
        pca_drift_items = drift_res.get("components", [])
        drift_metadata = drift_res
    else:
        stored_drift = head_version.get("pca_drift") or dataset_pca_drift or []
        pca_drift_items = stored_drift if isinstance(stored_drift, list) else []
        drift_metadata = {
            "status": "stored_snapshot" if pca_drift_items else "no_stored_files",
            "message": (
                "Loaded stored PCA drift metrics."
                if pca_drift_items
                else "Raw version files are not stored for one or both selected versions, so PCA drift cannot be computed."
            ),
            "components": pca_drift_items,
            "max_shift": max((float(p.get("shift", 0)) for p in pca_drift_items), default=0.0),
            "reconstruction_mse": None,
            "drift_detected": any(float(p.get("shift", 0)) > 0.3 for p in pca_drift_items),
        }

    return {
        "base_version": base_version.get("version", "V1"),
        "head_version": head_version.get("version", "V2"),
        "row_diff": row_diff,
        "col_diff": col_diff,
        "quality_diff": quality_diff,
        "missing_diff": missing_diff,
        "dup_diff": dup_diff,
        "added_columns": added_cols,
        "removed_columns": removed_cols,
        "type_changes": type_changes,
        "pca_drift": pca_drift_items,
        "drift_metadata": drift_metadata,
    }
