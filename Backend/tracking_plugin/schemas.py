from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class TrackingConsent(BaseModel):
    upload_dataset_file: bool = False
    log_metadata: bool = True
    sync_lineage: bool = True
    log_version_hashes: bool = True


class SyncBatchPayload(BaseModel):
    session_id: str
    project_id: Optional[str] = None
    started_at: Optional[str] = None
    consent: Optional[TrackingConsent] = None
    environment: Optional[Dict[str, Any]] = {}
    datasets: Optional[List[Dict[str, Any]]] = []
    experiments: Optional[List[Dict[str, Any]]] = []
    preprocessing: Optional[List[Dict[str, Any]]] = []


class SessionUpdatePayload(BaseModel):
    status: Optional[str] = None  # active, paused, closed, discarded
    consent: Optional[TrackingConsent] = None


class TrackingSessionLog(BaseModel):
    type: str  # dataset, experiment, model, preprocessing
    time: str
    title: str
    desc: str
    name: Optional[str] = None
    version: Optional[str] = None
    action: Optional[str] = None
    model: Optional[str] = None
    accuracy: Optional[float] = None
    status: Optional[str] = None
    epochs: Optional[int] = None
    size: Optional[str] = None
    meta: Optional[Dict[str, Any]] = None
