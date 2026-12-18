import hashlib
from pathlib import Path
from typing import Any, Union


def compute_sha256(file_input: Union[str, Path, bytes]) -> str:
    """
    Computes a deterministic SHA-256 fingerprint matching the ResearchOS backend.
    """
    hasher = hashlib.sha256()

    if isinstance(file_input, bytes):
        hasher.update(file_input)
        return hasher.hexdigest()

    path = Path(file_input)
    if not path.exists() or not path.is_file():
        return ""

    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)

    return hasher.hexdigest()


def compute_dataframe_sha256(df: Any) -> str:
    """
    Computes a deterministic SHA-256 fingerprint for an in-memory DataFrame
    when no backing file exists on disk (e.g., SQL query results).
    """
    try:
        import pandas as pd

        if isinstance(df, pd.DataFrame):
            hashed = pd.util.hash_pandas_object(df, index=True).values.tobytes()
            cols = ",".join(str(c) for c in df.columns).encode("utf-8")
            h = hashlib.sha256()
            h.update(cols)
            h.update(b"|")
            h.update(hashed)
            return h.hexdigest()
    except Exception:
        pass
    return ""
