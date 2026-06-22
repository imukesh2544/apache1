from fastapi import APIRouter
router = APIRouter()

@router.get("/health")
async def health():
    return {"status": "ok", "service": "StratEdge Pro"}

@router.get("/")
async def root():
    return {"message": "StratEdge Pro API", "docs": "/api/docs"}
