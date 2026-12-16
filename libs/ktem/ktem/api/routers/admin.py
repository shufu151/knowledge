from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ktem.db.engine import engine
from ktem.db.models import Settings

from ..dependencies import require_admin
from ..schemas import PlatformSettings
from ..services.retention import PLATFORM_SETTINGS_USER, RETENTION_KEY, get_retention_days
from .. import task_store

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/settings")
def read_platform_settings(admin=Depends(require_admin)):
    return PlatformSettings(retention_days=get_retention_days())


@router.put("/settings")
def save_platform_settings(payload: PlatformSettings, admin=Depends(require_admin)):
    with Session(engine) as session:
        row = session.execute(
            select(Settings).where(Settings.user == PLATFORM_SETTINGS_USER)
        ).scalars().first()
        if row is None:
            row = Settings(user=PLATFORM_SETTINGS_USER, setting={})
        row.setting = {**(row.setting or {}), RETENTION_KEY: payload.retention_days}
        session.add(row)
        session.commit()
    return payload


@router.get("/tool-audit")
def read_tool_audit(limit: int = 100, admin=Depends(require_admin)):
    return task_store.recent_tool_calls(limit)
