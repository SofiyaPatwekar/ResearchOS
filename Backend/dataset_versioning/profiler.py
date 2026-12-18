import io
import json
from pathlib import Path
from typing import Dict, Any, Union
import pandas as pd
import numpy as np

def load_dataframe(file_input: Union[str, Path, bytes], original_filename: str = "") -> pd.DataFrame:
    """
    Robust dataset loader supporting:
    - CSV, TSV, PSV, semicolon-delimited tabular files
    - Parquet (.parquet, .pq)
    - JSON / JSONL / NDJSON
    - Excel (.xlsx, .xls, .xlsm)
    - NumPy (.npy, .npz)
    - Text / NLP corpora (.txt, .log, .md)
    - Safe fallback: wraps arbitrary binary or unstructured assets into a valid DataFrame
    """
    ext = Path(original_filename).suffix.lower() if original_filename else ".csv"

    # Normalize bytes into buffer
    if isinstance(file_input, bytes):
        raw_bytes = file_input
    else:
        try:
            with open(file_input, "rb") as f:
                raw_bytes = f.read()
        except Exception:
            raw_bytes = b""

    buffer = io.BytesIO(raw_bytes)

    # 1. Parquet
    if ext in (".parquet", ".pq"):
        try:
            return pd.read_parquet(buffer)
        except Exception:
            buffer.seek(0)

    # 2. Excel Spreadsheets
    if ext in (".xlsx", ".xls", ".xlsm"):
        try:
            return pd.read_excel(buffer)
        except Exception:
            buffer.seek(0)

    # 3. JSON / JSONL / NDJSON
    if ext in (".json", ".jsonl", ".ndjson"):
        try:
            return pd.read_json(buffer)
        except Exception:
            buffer.seek(0)
            try:
                return pd.read_json(buffer, lines=True)
            except Exception:
                buffer.seek(0)
                try:
                    data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                    if isinstance(data, list):
                        return pd.DataFrame(data)
                    elif isinstance(data, dict):
                        return pd.DataFrame([data])
                except Exception:
                    buffer.seek(0)

    # 4. TSV / Tab-separated
    if ext in (".tsv", ".tab"):
        try:
            return pd.read_csv(buffer, sep="\t")
        except Exception:
            buffer.seek(0)

    # 5. NumPy Arrays
    if ext in (".npy", ".npz"):
        try:
            arr = np.load(buffer, allow_pickle=False)
            if hasattr(arr, "files"): # npz archive
                first_key = arr.files[0]
                arr = arr[first_key]
            if arr.ndim == 1:
                return pd.DataFrame({"value": arr})
            elif arr.ndim == 2:
                return pd.DataFrame(arr, columns=[f"dim_{i}" for i in range(arr.shape[1])])
        except Exception:
            buffer.seek(0)

    # 6. Text / NLP documents
    if ext in (".txt", ".text", ".log", ".md", ".corpus", ".rtf"):
        try:
            text_str = raw_bytes.decode("utf-8", errors="replace")
            lines = [l.strip() for l in text_str.splitlines() if l.strip()]
            if lines:
                return pd.DataFrame({"line": range(1, len(lines) + 1), "text": lines})
        except Exception:
            buffer.seek(0)

    # 7. Standard CSV with automatic delimiter detection
    try:
        buffer.seek(0)
        return pd.read_csv(buffer)
    except Exception:
        buffer.seek(0)
        try:
            return pd.read_csv(buffer, sep=None, engine="python")
        except Exception:
            pass

    # 8. Try reading as plain text lines
    try:
        text_str = raw_bytes.decode("utf-8", errors="replace")
        lines = [l.strip() for l in text_str.splitlines() if l.strip()]
        if lines:
            return pd.DataFrame({"line_number": range(1, len(lines) + 1), "content": lines})
    except Exception:
        pass

    # 9. Resilient fallback for binary/media files (e.g., images, zip, weights)
    # Allows the system to catalog and version ANY file without throwing a 400 or 500 error!
    return pd.DataFrame([{
        "file_name": original_filename or "asset",
        "file_extension": ext.lstrip(".").upper() or "BINARY",
        "size_bytes": len(raw_bytes),
        "status": "cataloged_and_versioned"
    }])

def format_size(bytes_len: int) -> str:
    if bytes_len < 1024:
        return f"{bytes_len} B"
    elif bytes_len < 1024 * 1024:
        return f"{bytes_len / 1024:.1f} KB"
    elif bytes_len < 1024 * 1024 * 1024:
        return f"{bytes_len / (1024 * 1024):.1f} MB"
    else:
        return f"{bytes_len / (1024 * 1024 * 1024):.2f} GB"

def profile_dataset(df: pd.DataFrame, file_size_bytes: int = 0) -> Dict[str, Any]:
    """
    Comprehensive dataset profiler using Pandas.
    Extracts row/col counts, schemas, missing values, duplicates, and quality score.
    """
    total_rows = len(df)
    total_cols = len(df.columns)

    # Missing values
    total_cells = total_rows * total_cols if total_rows > 0 and total_cols > 0 else 1
    total_nulls = int(df.isnull().sum().sum())
    missing_pct = round((total_nulls / total_cells) * 100, 2)

    # Duplicates
    dup_rows = int(df.duplicated().sum())
    dup_pct = round((dup_rows / total_rows * 100), 2) if total_rows > 0 else 0.0

    # Column Schema + Consistency Checks
    schema = []
    mixed_or_empty_cols = 0
    outlier_cells = 0
    numeric_cells = 0

    for col in df.columns:
        col_series = df[col]
        dtype_str = str(col_series.dtype)
        # Friendly type name
        if "int" in dtype_str:
            friendly_type = "Integer"
        elif "float" in dtype_str:
            friendly_type = "Float"
        elif "bool" in dtype_str:
            friendly_type = "Boolean"
        elif "datetime" in dtype_str:
            friendly_type = "DateTime"
        else:
            friendly_type = "String / Categorical"

        null_cnt = int(col_series.isnull().sum())
        null_col_pct = round((null_cnt / total_rows * 100), 1) if total_rows > 0 else 0.0
        unique_cnt = int(col_series.nunique(dropna=True))

        if null_col_pct >= 95.0:
            mixed_or_empty_cols += 1
        elif friendly_type == "String / Categorical" and total_rows >= 10:
            non_null = col_series.dropna()
            if len(non_null) > 0:
                numeric_like = pd.to_numeric(non_null, errors="coerce").notna().sum()
                if 0 < numeric_like < len(non_null):
                    mixed_or_empty_cols += 1

        if pd.api.types.is_numeric_dtype(col_series) and not pd.api.types.is_bool_dtype(col_series):
            non_null_num = col_series.dropna()
            n_num = len(non_null_num)
            if n_num >= 8 and unique_cnt > 2:
                numeric_cells += n_num
                q1 = float(non_null_num.quantile(0.25))
                q3 = float(non_null_num.quantile(0.75))
                iqr = q3 - q1
                if iqr > 0:
                    lower = q1 - 1.5 * iqr
                    upper = q3 + 1.5 * iqr
                    outlier_cells += int(((non_null_num < lower) | (non_null_num > upper)).sum())

        # Sample values (up to 3 non-null converted to strings)
        samples = [str(v) for v in col_series.dropna().head(3).tolist()]

        schema.append({
            "name": str(col),
            "type": friendly_type,
            "raw_type": dtype_str,
            "null_count": null_cnt,
            "null_pct": null_col_pct,
            "unique_count": unique_cnt,
            "samples": samples,
        })

    # Quality dimensions (0-100 each)
    consistency_issue_pct = round((mixed_or_empty_cols / total_cols * 100), 2) if total_cols > 0 else 0.0
    outlier_pct = round((outlier_cells / numeric_cells * 100), 2) if numeric_cells > 0 else 0.0

    completeness = max(0.0, round(100.0 - missing_pct, 1))
    uniqueness = max(0.0, round(100.0 - dup_pct, 1))
    consistency = max(0.0, round(100.0 - consistency_issue_pct, 1))
    range_hygiene = max(0.0, round(100.0 - min(outlier_pct * 2.0, 100.0), 1))

    # Weighted quality score (0-100)
    quality_score = max(
        5,
        min(
            100,
            int(round(
                completeness * 0.35
                + uniqueness * 0.25
                + consistency * 0.20
                + range_hygiene * 0.20
            )),
        ),
    )

    quality_breakdown = [
        {
            "label": "Completeness",
            "metric": "Completeness",
            "score": completeness,
            "status": "Good" if completeness >= 90 else "Review" if completeness >= 75 else "Warning",
            "issues": total_nulls,
            "detail": (
                "No missing cells detected across all columns."
                if total_nulls == 0
                else f"{total_nulls:,} missing cells ({missing_pct}% of dataset)."
            ),
        },
        {
            "label": "Uniqueness",
            "metric": "Uniqueness",
            "score": uniqueness,
            "status": "Good" if uniqueness >= 90 else "Review" if uniqueness >= 75 else "Warning",
            "issues": dup_rows,
            "detail": (
                "All rows are unique (0 exact duplicates)."
                if dup_rows == 0
                else f"{dup_rows:,} duplicate rows ({dup_pct}% of rows)."
            ),
        },
        {
            "label": "Schema Consistency",
            "metric": "Schema Consistency",
            "score": consistency,
            "status": "Good" if consistency >= 90 else "Review" if consistency >= 75 else "Warning",
            "issues": mixed_or_empty_cols,
            "detail": (
                f"All {total_cols} columns have consistent types and values."
                if mixed_or_empty_cols == 0
                else f"{mixed_or_empty_cols} column(s) mostly empty or mixed-type."
            ),
        },
        {
            "label": "Outlier Hygiene",
            "metric": "Outlier Hygiene",
            "score": range_hygiene,
            "status": "Good" if range_hygiene >= 90 else "Review" if range_hygiene >= 75 else "Warning",
            "issues": outlier_cells,
            "detail": (
                "Numeric distributions are within expected IQR bounds."
                if outlier_cells == 0
                else f"{outlier_cells:,} extreme IQR outlier values ({outlier_pct}% of numeric cells)."
            ),
        },
    ]

    size_str = format_size(file_size_bytes) if file_size_bytes > 0 else format_size(df.memory_usage(deep=True).sum())

    return {
        "rows_count": total_rows,
        "columns_count": total_cols,
        "size_str": size_str,
        "size_bytes": file_size_bytes or int(df.memory_usage(deep=True).sum()),
        "missing_values_count": total_nulls,
        "missing_values_pct": missing_pct,
        "duplicates_count": dup_rows,
        "duplicates_pct": dup_pct,
        "quality_score": quality_score,
        "quality_breakdown": quality_breakdown,
        "column_schema": schema,
    }
