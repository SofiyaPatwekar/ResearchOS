import importlib.metadata
import os
import platform
import subprocess
import sys
from typing import Any, Dict

_KEY_PACKAGES = (
    "pandas",
    "numpy",
    "scikit-learn",
    "scipy",
    "xgboost",
    "lightgbm",
    "torch",
    "tensorflow",
    "transformers",
    "polars",
)


def _get_git_info() -> Dict[str, Any]:
    git_meta: Dict[str, Any] = {}
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        ).decode("utf-8").strip()
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        ).decode("utf-8").strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain"],
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        ).decode("utf-8").strip()
        git_meta = {
            "commit": commit,
            "branch": branch,
            "dirty": bool(status),
        }
    except Exception:
        pass
    return git_meta


def capture_environment() -> Dict[str, Any]:
    """Captures runtime Python, hardware, ML package, and Git metadata."""
    packages: Dict[str, str] = {}
    for pkg in _KEY_PACKAGES:
        try:
            packages[pkg] = importlib.metadata.version(pkg)
        except Exception:
            pass

    gpu_info = "CPU"
    try:
        if "torch" in sys.modules:
            import torch

            if torch.cuda.is_available():
                gpu_info = torch.cuda.get_device_name(0)
    except Exception:
        pass

    env: Dict[str, Any] = {
        "python_version": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "accelerator": gpu_info,
        "packages": packages,
    }
    git_info = _get_git_info()
    if git_info:
        env["git"] = git_info
    return env
