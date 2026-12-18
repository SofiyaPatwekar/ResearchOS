import importlib
from html import escape
from typing import Any, Dict, Optional

from .consent import ConsentConfig


def render_notebook_summary(
    summary: Dict[str, Any],
    consent: Optional[ConsentConfig] = None,
) -> str:
    """Builds a clean HTML summary card for Jupyter / Google Colab output cells."""
    cfg = consent or ConsentConfig()
    ds = summary.get("datasets_touched", [])
    exps = summary.get("experiments_run", [])
    prep = summary.get("preprocessing_steps", [])

    ds_items = "".join(
        f"<li><b>{escape(str(d.get('name')))}</b> ({d.get('rows_count', 0)}×{d.get('columns_count', 0)})</li>"
        for d in ds
    ) or "<li><i>None</i></li>"

    exp_items = "".join(
        f"<li><b>{escape(str(e.get('model_name')))}</b> — {escape(str(e.get('duration_str', '0s')))} "
        f"{escape(str(e.get('metrics', {})))}</li>"
        for e in exps
    ) or "<li><i>None</i></li>"

    return (
        "<div style='border:1px solid #cbd5e1;border-radius:10px;padding:14px;font-family:sans-serif;max-width:640px'>"
        f"<div style='font-weight:700;color:#0f766e;margin-bottom:6px'>ResearchOS Session: "
        f"{escape(str(summary.get('session_id')))}</div>"
        f"<div style='font-size:12px;color:#475569;margin-bottom:8px'>"
        f"Datasets: {len(ds)} · Preprocessing: {len(prep)} · Experiments: {len(exps)} · "
        f"Upload raw files: {'Yes' if cfg.upload_dataset_file else 'No'}</div>"
        f"<div style='font-size:13px'><b>Datasets</b><ul>{ds_items}</ul>"
        f"<b>Experiments</b><ul>{exp_items}</ul></div>"
        "</div>"
    )


def load_ipython_extension(ipython: Any):
    """
    Registers `%researchos` line magic inside Jupyter/IPython.
    Usage: `%researchos start` | `%researchos status` | `%researchos stop` | `%researchos sync`
    """
    magic_mod = importlib.import_module("IPython.core.magic")
    display_mod = importlib.import_module("IPython.display")
    register_line_magic = magic_mod.register_line_magic
    HTML = display_mod.HTML
    display = display_mod.display
    from . import start, status, stop, sync

    @register_line_magic
    def researchos(line: str):
        parts = line.strip().split()
        cmd = parts[0].lower() if parts else "status"
        if cmd == "start":
            project = parts[1] if len(parts) > 1 else None
            return start(project_id=project)
        if cmd == "stop":
            summary = stop(auto_prompt=False)
            display(HTML(render_notebook_summary(summary)))
            return summary
        if cmd == "sync":
            return sync()
        summary = status()
        display(HTML(render_notebook_summary(summary)))
        return summary
