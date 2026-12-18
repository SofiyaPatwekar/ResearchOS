from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from core.auth import get_current_user
from core.database import db_get, db_get_one, db_patch
from tracking_plugin.schemas import SessionUpdatePayload, SyncBatchPayload
from tracking_plugin.service import (
    delete_tracking_session,
    ingest_sdk_dataset_file,
    process_tracking_batch,
)

router = APIRouter(prefix="/api/tracking", tags=["Tracking SDK"])

_ALLOWED_STATUSES = {"active", "paused", "closed", "discarded"}


@router.get("")
@router.get("/sessions")
async def get_tracking_sessions(user: dict = Depends(get_current_user)):
    """Returns tracking sessions for the current user."""
    token = user["_token"]
    user_id = user["id"]
    return await db_get(
        "tracking_sessions",
        token,
        {"user_id": f"eq.{user_id}", "order": "last_ping.desc"},
    )


@router.get("/sessions/{session_id}")
async def get_tracking_session(session_id: str, user: dict = Depends(get_current_user)):
    """Returns a single tracking session owned by the current user."""
    token = user["_token"]
    user_id = user["id"]
    session = await db_get_one(
        "tracking_sessions",
        token,
        {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
    )
    if not session:
        raise HTTPException(status_code=404, detail="Tracking session not found")
    return session


@router.patch("/sessions/{session_id}")
async def update_tracking_session(
    session_id: str,
    payload: SessionUpdatePayload,
    user: dict = Depends(get_current_user),
):
    """Updates tracking session status or saved consent preferences."""
    token = user["_token"]
    user_id = user["id"]
    update_fields = {}

    if payload.status is not None:
        if payload.status not in _ALLOWED_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status '{payload.status}'")
        update_fields["status"] = payload.status

    if payload.consent is not None:
        update_fields["consent"] = payload.consent.model_dump()

    if not update_fields:
        raise HTTPException(status_code=400, detail="No fields to update")

    res = await db_patch(
        "tracking_sessions",
        token,
        {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
        update_fields,
    )
    if not res:
        raise HTTPException(status_code=404, detail="Tracking session not found")
    return {"status": "success", "session": res}


@router.delete("/sessions/{session_id}")
async def remove_tracking_session(session_id: str, user: dict = Depends(get_current_user)):
    """Deletes a tracking session owned by the current user."""
    token = user["_token"]
    user_id = user["id"]
    existing = await db_get_one(
        "tracking_sessions",
        token,
        {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Tracking session not found")

    ok = await delete_tracking_session(token, user_id, session_id)
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to delete tracking session")
    return {"status": "deleted", "session_id": session_id}


@router.post("/sync")
async def sync_tracking_batch(
    payload: SyncBatchPayload,
    user: dict = Depends(get_current_user),
):
    """Receives confirmed tracking event batch from Python SDK or web UI."""
    token = user["_token"]
    user_id = user["id"]
    try:
        return await process_tracking_batch(token, user_id, payload.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to process tracking batch: {exc}")


@router.post("/upload-dataset")
async def upload_sdk_dataset(
    file: UploadFile = File(...),
    dataset_name: str = Form(...),
    session_id: Optional[str] = Form(None),
    project_id: Optional[str] = Form(None),
    sha256: Optional[str] = Form(None),
    user: dict = Depends(get_current_user),
):
    """Receives an explicitly consented raw dataset file from the Python SDK."""
    token = user["_token"]
    user_id = user["id"]
    file_bytes = await file.read()
    try:
        return await ingest_sdk_dataset_file(
            token=token,
            user_id=user_id,
            file_bytes=file_bytes,
            filename=file.filename or dataset_name,
            dataset_name=dataset_name,
            session_id=session_id,
            project_id=project_id,
            expected_sha256=sha256 or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to ingest SDK dataset file: {exc}")


@router.post("/session/toggle")
async def toggle_session_status(
    session_id: str,
    status: str,  # active, paused, closed
    user: dict = Depends(get_current_user),
):
    if status not in _ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status '{status}'")

    token = user["_token"]
    user_id = user["id"]
    res = await db_patch(
        "tracking_sessions",
        token,
        {"session_token": f"eq.{session_id}", "user_id": f"eq.{user_id}"},
        {"status": status},
    )
    if not res:
        raise HTTPException(status_code=404, detail="Tracking session not found")
    return {"status": "success", "session": res}
