"""Admin dashboard: anonymous accuracy numbers only (services/metrics.py). No student data."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import User
from ..services import metrics

router = APIRouter(prefix="/api/admin", tags=["admin"])


def get_admin(user: User = Depends(get_current_user)) -> User:
    if not metrics.is_admin(user):
        raise HTTPException(403, "Admins only. Add your email to ADMIN_EMAILS on the server.")
    return user


@router.get("/metrics")
def admin_metrics(days: int = Query(30, ge=1, le=365), _: User = Depends(get_admin), db: Session = Depends(get_db)):
    return metrics.summary(db, days)
