"""API endpoints for the Research Copilot."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.auth import get_current_user
from . import agent, data, tools

router = APIRouter(prefix="/api/copilot", tags=["Research Copilot"])


async def project_data(project_id: str, user: dict = Depends(get_current_user)):
    try:
        loaded = await data.load_project(project_id, user["id"], user["_token"])
    except data.DataError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if loaded is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return loaded


@router.get("/best")
async def best(task_type: Optional[str] = None, project=Depends(project_data)):
    return tools.best_experiment(project, task_type)


@router.get("/find")
async def find(learning_rate: Optional[float] = None, epochs: Optional[int] = None,
               dataset_version: Optional[str] = None, model: Optional[str] = None,
               project=Depends(project_data)):
    return tools.find_experiments(project, learning_rate, epochs, dataset_version, model)


@router.get("/compare")
async def compare(first: str, second: str, project=Depends(project_data)):
    return tools.compare_experiments(project, first, second)


@router.get("/lineage")
async def lineage(experiment: str, project=Depends(project_data)):
    return tools.trace_lineage(project, experiment)


class Question(BaseModel):
    project_id: Optional[str] = None      # None = across all of the user's projects
    question: str = Field(min_length=1, max_length=1000)
    history: list[dict] = Field(default_factory=list, max_length=12)   # earlier messages of this chat


@router.post("/ask")
async def ask(body: Question, user: dict = Depends(get_current_user)):
    """Plain-English question, answered by the ReAct agent."""
    if body.project_id:
        project = await project_data(body.project_id, user)
    else:
        try:
            project = await data.load_workspace(user["id"], user["_token"])
        except data.DataError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
    return await agent.ask(project, body.question, history=body.history)
