"""The only file in the Copilot that reads the database.

If a teammate renames a table or column, fix it here.
"""
import httpx

from core.config import SUPABASE_URL
from core.database import get_db_headers


class DataError(Exception):
    """The database could not be read. This is different from "no records"."""


async def fetch(table: str, token: str, params: dict) -> list:
    # core.database.db_get returns [] on errors, which would make the Copilot
    # say "nothing found" when the database is actually failing. So we raise.
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"{SUPABASE_URL}/rest/v1/{table}",
                headers=get_db_headers(token),
                params=params,
            )
    except httpx.HTTPError as exc:
        raise DataError(f"Could not reach the database ({table}).") from exc
    if resp.status_code not in (200, 206):
        raise DataError(f"Could not read {table} (status {resp.status_code}).")
    return resp.json()


async def load_project(project_id: str, user_id: str, token: str):
    """Everything the Copilot may see for ONE project, or None if not allowed."""
    mine = {"user_id": f"eq.{user_id}"}
    in_project = {**mine, "project_id": f"eq.{project_id}"}

    projects = await fetch("projects", token, {**mine, "id": f"eq.{project_id}"})
    if not projects:
        return None
    project_row = projects[0]

    datasets = await fetch("datasets", token, in_project)
    experiments = await fetch("experiments", token, {**in_project, "order": "created_at.asc"})

    versions = []
    if datasets:
        ids = ",".join(d["id"] for d in datasets)
        versions = await fetch("dataset_versions", token, {"dataset_id": f"in.({ids})"})

    sessions = await fetch("tracking_sessions", token, {
        **in_project, "select": "experiment_id,project_id,logs", "order": "created_at.desc", "limit": "200"})

    # Lineage tables have no project_id column; tools.py narrows these down.
    nodes = await fetch("lineage_nodes", token, mine)
    edges = await fetch("lineage_edges", token, mine)

    return _package([project_row], project_id, datasets, versions, experiments, sessions, nodes, edges, False)


async def load_workspace(user_id: str, token: str):
    """Everything the Copilot may see across ALL of one user's projects (still only their own rows)."""
    mine = {"user_id": f"eq.{user_id}"}
    projects = await fetch("projects", token, mine)
    datasets = await fetch("datasets", token, mine) if projects else []
    experiments = await fetch("experiments", token, {**mine, "order": "created_at.asc"}) if projects else []
    versions = []
    if datasets:
        ids = ",".join(d["id"] for d in datasets)
        versions = await fetch("dataset_versions", token, {"dataset_id": f"in.({ids})"})
    sessions = await fetch("tracking_sessions", token, {
        **mine, "select": "experiment_id,project_id,logs", "order": "created_at.desc", "limit": "200"}) if projects else []
    nodes = await fetch("lineage_nodes", token, mine) if projects else []
    edges = await fetch("lineage_edges", token, mine) if projects else []
    return _package(projects, None, datasets, versions, experiments, sessions, nodes, edges, True)


def _package(projects, project_id, datasets, versions, experiments, sessions, nodes, edges, workspace):
    names = {p["id"]: p.get("name") for p in projects}
    owner = {d["id"]: d.get("project_id") for d in datasets}
    for row in datasets + experiments + sessions:
        row["project_name"] = names.get(row.get("project_id"))
    for v in versions:                       # versions belong to a project through their dataset
        v["project_id"] = owner.get(v.get("dataset_id"))
        v["project_name"] = names.get(v["project_id"])
    return {"project_id": project_id, "project_ids": set(names), "projects": projects,
            "workspace": workspace, "datasets": datasets, "versions": versions,
            "experiments": experiments, "sessions": sessions, "nodes": nodes, "edges": edges}
