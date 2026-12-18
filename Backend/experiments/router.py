from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime
from core.auth import get_current_user
from core.database import db_get, db_get_one, db_post, db_patch, db_delete, log_activity

router = APIRouter(prefix="/api/experiments", tags=["Experiments"])


def _normalize_hyperparams(raw_hp: Any, notes: Optional[str] = None) -> List[Dict[str, Any]]:
    """Normalize hyperparams into a consistent [{name, value, type}] list."""
    normalized: List[Dict[str, Any]] = []
    if isinstance(raw_hp, list):
        for item in raw_hp:
            if isinstance(item, dict):
                name = item.get("name") or item.get("key")
                if not name:
                    continue
                val = item.get("value")
                hp_type = item.get("type") or (
                    "bool" if isinstance(val, bool) else "number" if isinstance(val, (int, float)) else "string"
                )
                normalized.append({"name": str(name), "value": val, "type": hp_type})
    elif isinstance(raw_hp, dict):
        for k, v in raw_hp.items():
            if k == "notes":
                if v and not notes:
                    notes = str(v)
                continue
            hp_type = "bool" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "string"
            normalized.append({"name": str(k), "value": v, "type": hp_type})

    if notes:
        normalized = [h for h in normalized if h.get("type") != "note"]
        normalized.append({"name": "notes", "value": notes, "type": "note"})
    return normalized


async def enrich_experiments(token: str, user_id: str, experiments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach dataset_name and project_name to experiment records for UI display."""
    if not experiments:
        return experiments

    datasets = await db_get("datasets", token, {"user_id": f"eq.{user_id}"})
    projects = await db_get("projects", token, {"user_id": f"eq.{user_id}"})
    ds_map = {d["id"]: d.get("name") for d in datasets if d.get("id")}
    proj_map = {p["id"]: p.get("name") for p in projects if p.get("id")}

    for exp in experiments:
        ds_id = exp.get("dataset_id")
        proj_id = exp.get("project_id")
        if ds_id and ds_id in ds_map and not exp.get("dataset_name"):
            exp["dataset_name"] = ds_map[ds_id]
        if proj_id and proj_id in proj_map and not exp.get("project_name"):
            exp["project_name"] = proj_map[proj_id]
    return experiments


class ExperimentCreate(BaseModel):
    name: str
    model: str
    model_family: Optional[str] = "Transformer"
    project_id: Optional[str] = None
    dataset_id: Optional[str] = None
    dataset_version: Optional[str] = "V1"
    framework: Optional[str] = "PyTorch"
    gpu: Optional[str] = "CPU"
    epochs: Optional[int] = 10
    batch_size: Optional[int] = 32
    learning_rate: Optional[float] = 0.001
    status: Optional[str] = "queued"
    accuracy: Optional[float] = None
    precision: Optional[float] = None
    recall: Optional[float] = None
    f1: Optional[float] = None
    loss: Optional[float] = None
    auc: Optional[float] = None
    execution_time: Optional[str] = "0s"
    hyperparams: Optional[Any] = []
    metrics_history: Optional[List[Dict[str, Any]]] = []
    roc_curve: Optional[List[Dict[str, Any]]] = []
    confusion_matrix: Optional[List[List[int]]] = []
    confusion_labels: Optional[List[str]] = []
    notes: Optional[str] = None


class ExperimentUpdate(BaseModel):
    status: Optional[str] = None
    accuracy: Optional[float] = None
    precision: Optional[float] = None
    recall: Optional[float] = None
    f1: Optional[float] = None
    loss: Optional[float] = None
    auc: Optional[float] = None
    execution_time: Optional[str] = None
    hyperparams: Optional[Any] = None
    metrics_history: Optional[List[Dict[str, Any]]] = None
    roc_curve: Optional[List[Dict[str, Any]]] = None
    confusion_matrix: Optional[List[List[int]]] = None
    confusion_labels: Optional[List[str]] = None
    notes: Optional[str] = None


@router.get("")
async def list_experiments(user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]
    exps = await db_get("experiments", token, {
        "user_id": f"eq.{user_id}",
        "order": "created_at.desc",
    })
    return await enrich_experiments(token, user_id, exps)


@router.post("")
async def create_experiment(data: ExperimentCreate, user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]

    allowed_statuses = {"queued", "running", "completed", "failed"}
    status_val = data.status if data.status in allowed_statuses else "queued"
    normalized_hp = _normalize_hyperparams(data.hyperparams, data.notes)

    payload: Dict[str, Any] = {
        "user_id": user_id,
        "name": data.name,
        "model": data.model,
        "model_family": data.model_family or "Transformer",
        "project_id": data.project_id if data.project_id not in (None, "", "null") else None,
        "dataset_id": data.dataset_id if data.dataset_id not in (None, "", "null") else None,
        "dataset_version": data.dataset_version or "V1",
        "framework": data.framework or "PyTorch",
        "gpu": data.gpu or "CPU",
        "epochs": data.epochs,
        "batch_size": data.batch_size,
        "learning_rate": data.learning_rate,
        "hyperparams": normalized_hp,
        "metrics_history": data.metrics_history or [],
        "roc_curve": data.roc_curve or [],
        "confusion_matrix": data.confusion_matrix or [],
        "confusion_labels": data.confusion_labels or [],
        "execution_time": data.execution_time or "0s",
        "status": status_val,
    }
    for metric_key in ("accuracy", "precision", "recall", "f1", "loss", "auc"):
        val = getattr(data, metric_key)
        if val is not None:
            payload[metric_key] = val

    created = await db_post("experiments", token, payload)
    if not created:
        raise HTTPException(status_code=500, detail="Failed to create experiment")

    await log_activity(
        token, user_id,
        f"Logged experiment {data.name} using {data.model}",
        icon="exp",
        activity_type="experiment",
    )
    enriched = await enrich_experiments(token, user_id, [created])
    return enriched[0]


@router.patch("/{experiment_id}")
async def update_experiment(experiment_id: str, data: ExperimentUpdate, user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]

    existing = await db_get_one("experiments", token, {
        "id": f"eq.{experiment_id}",
        "user_id": f"eq.{user_id}",
    })
    if not existing:
        raise HTTPException(status_code=404, detail="Experiment not found")

    updates: Dict[str, Any] = {"updated_at": datetime.utcnow().isoformat()}
    if data.status is not None:
        if data.status not in {"queued", "running", "completed", "failed"}:
            raise HTTPException(status_code=400, detail="Invalid status")
        updates["status"] = data.status
    for field in ("accuracy", "precision", "recall", "f1", "loss", "auc", "execution_time", "metrics_history", "roc_curve", "confusion_matrix", "confusion_labels"):
        val = getattr(data, field)
        if val is not None:
            updates[field] = val
    if data.hyperparams is not None or data.notes is not None:
        base_hp = data.hyperparams if data.hyperparams is not None else existing.get("hyperparams", [])
        updates["hyperparams"] = _normalize_hyperparams(base_hp, data.notes)

    updated = await db_patch(
        "experiments",
        token,
        {"id": f"eq.{experiment_id}", "user_id": f"eq.{user_id}"},
        updates,
    )
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update experiment")

    if data.status in ("completed", "failed"):
        acc_note = f" (accuracy: {updates['accuracy']}%)" if "accuracy" in updates else ""
        await log_activity(
            token, user_id,
            f"Experiment {existing.get('name', experiment_id[:8])} marked {data.status}{acc_note}",
            icon="exp",
            activity_type="experiment",
        )

    enriched = await enrich_experiments(token, user_id, [updated])
    return enriched[0]


@router.get("/{experiment_id}")
async def get_experiment(experiment_id: str, user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]

    exp = await db_get_one("experiments", token, {
        "id": f"eq.{experiment_id}",
        "user_id": f"eq.{user_id}",
    })
    if not exp:
        raise HTTPException(status_code=404, detail="Experiment not found")
    enriched = await enrich_experiments(token, user_id, [exp])
    return enriched[0]


@router.delete("/{experiment_id}")
async def delete_experiment(experiment_id: str, user: dict = Depends(get_current_user)):
    token = user["_token"]
    user_id = user["id"]

    existing = await db_get_one("experiments", token, {
        "id": f"eq.{experiment_id}",
        "user_id": f"eq.{user_id}",
    })
    if not existing:
        raise HTTPException(status_code=404, detail="Experiment not found")

    exp_node_id = f"node-exp-{experiment_id[:8]}"
    await db_delete("lineage_edges", token, {"to_node": f"eq.{exp_node_id}", "user_id": f"eq.{user_id}"})
    await db_delete("lineage_nodes", token, {"node_id": f"eq.{exp_node_id}", "user_id": f"eq.{user_id}"})

    deleted = await db_delete("experiments", token, {
        "id": f"eq.{experiment_id}",
        "user_id": f"eq.{user_id}",
    })
    if not deleted:
        raise HTTPException(status_code=500, detail="Failed to delete experiment")

    await log_activity(
        token, user_id,
        f"Deleted experiment {existing.get('name', experiment_id[:8])}",
        icon="exp",
        activity_type="experiment",
    )
    return {"status": "deleted", "id": experiment_id}
