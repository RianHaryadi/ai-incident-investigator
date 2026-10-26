"""Service catalog endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.repositories.services import list_services
from app.schemas.telemetry import ServiceOut

router = APIRouter(tags=["services"])


@router.get("/services", response_model=list[ServiceOut])
def get_services(db: Session = Depends(get_db)) -> list[ServiceOut]:
    return [ServiceOut.model_validate(service) for service in list_services(db)]
