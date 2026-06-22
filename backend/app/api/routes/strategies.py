"""
Strategies API Router
Save, load, version, and manage trading strategies.
"""
import uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional
import json
from pathlib import Path
from datetime import datetime

from app.core.config import settings

router = APIRouter()

STORE_PATH = Path(settings.DATA_DIR) / "strategies.json"


def _load_store() -> dict:
    if STORE_PATH.exists():
        return json.loads(STORE_PATH.read_text())
    return {"strategies": []}


def _save_store(data: dict):
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STORE_PATH.write_text(json.dumps(data, indent=2, default=str))


class StrategyCreate(BaseModel):
    name: str
    description: Optional[str] = ""
    code: str
    tags: Optional[List[str]] = []


class StrategyUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    code: Optional[str] = None
    tags: Optional[List[str]] = None


@router.get("")
async def list_strategies():
    data = _load_store()
    return {"strategies": data["strategies"], "total": len(data["strategies"])}


@router.post("")
async def create_strategy(req: StrategyCreate):
    data = _load_store()
    strategy = {
        "id": str(uuid.uuid4()),
        "name": req.name,
        "description": req.description,
        "code": req.code,
        "tags": req.tags or [],
        "version": 1,
        "versions": [],
        "created_at": datetime.utcnow().isoformat(),
        "updated_at": datetime.utcnow().isoformat(),
    }
    data["strategies"].append(strategy)
    _save_store(data)
    return strategy


@router.get("/{strategy_id}")
async def get_strategy(strategy_id: str):
    data = _load_store()
    for s in data["strategies"]:
        if s["id"] == strategy_id:
            return s
    raise HTTPException(status_code=404, detail="Strategy not found")


@router.put("/{strategy_id}")
async def update_strategy(strategy_id: str, req: StrategyUpdate):
    data = _load_store()
    for s in data["strategies"]:
        if s["id"] == strategy_id:
            s["versions"].append({
                "version": s["version"],
                "code": s["code"],
                "saved_at": s["updated_at"],
            })
            s["version"] += 1
            if req.name is not None:
                s["name"] = req.name
            if req.description is not None:
                s["description"] = req.description
            if req.code is not None:
                s["code"] = req.code
            if req.tags is not None:
                s["tags"] = req.tags
            s["updated_at"] = datetime.utcnow().isoformat()
            _save_store(data)
            return s
    raise HTTPException(status_code=404, detail="Strategy not found")


@router.delete("/{strategy_id}")
async def delete_strategy(strategy_id: str):
    data = _load_store()
    before = len(data["strategies"])
    data["strategies"] = [s for s in data["strategies"] if s["id"] != strategy_id]
    if len(data["strategies"]) == before:
        raise HTTPException(status_code=404, detail="Strategy not found")
    _save_store(data)
    return {"deleted": True}


@router.get("/{strategy_id}/versions")
async def get_versions(strategy_id: str):
    data = _load_store()
    for s in data["strategies"]:
        if s["id"] == strategy_id:
            return {"versions": s.get("versions", []), "current_version": s["version"]}
    raise HTTPException(status_code=404, detail="Strategy not found")
