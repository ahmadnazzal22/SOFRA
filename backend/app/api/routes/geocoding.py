from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_user
from app.models.identity import User
from app.services import geocoding

router = APIRouter(prefix="/geocode", tags=["geocoding"])


@router.get("/search")
def geocode_search(
    q: str = Query(..., min_length=3, max_length=200),
    limit: int = Query(5, ge=1, le=8),
    user: User = Depends(get_current_user),
):
    del user
    results = geocoding.search(q, limit=limit)
    return {
        "results": [
            {
                "display_name": item.display_name,
                "latitude": item.latitude,
                "longitude": item.longitude,
                "place_type": item.place_type,
            }
            for item in results
        ]
    }


@router.get("/reverse")
def geocode_reverse(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    user: User = Depends(get_current_user),
):
    del user
    result = geocoding.reverse(latitude, longitude)
    return {
        "result": (
            {
                "display_name": result.display_name,
                "latitude": result.latitude,
                "longitude": result.longitude,
                "place_type": result.place_type,
            }
            if result is not None
            else None
        )
    }
