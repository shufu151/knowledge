import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlmodel import Session
from tzlocal import get_localzone

from ktem.db.engine import engine
from ktem.db.models import Conversation, Settings

PLATFORM_SETTINGS_USER = "__ktem_platform_settings__"
RETENTION_KEY = "retention_days"


def get_retention_days() -> int:
    with Session(engine) as session:
        row = session.execute(
            select(Settings).where(Settings.user == PLATFORM_SETTINGS_USER)
        ).scalars().first()
        return max(0, int((row.setting or {}).get(RETENTION_KEY, 0))) if row else 0


def cleanup_expired_data(application) -> dict[str, int]:
    retention_days = get_retention_days()
    if retention_days <= 0:
        return {"conversations": 0, "files": 0}

    cutoff = datetime.now(get_localzone()) - timedelta(days=retention_days)
    conversation_count = 0
    with Session(engine) as session:
        conversations = session.execute(
            select(Conversation).where(Conversation.date_updated < cutoff)
        ).scalars().all()
        for conversation in conversations:
            session.delete(conversation)
            conversation_count += 1
        session.commit()

    removed_files = 0
    from ktem.api.services.common import app_settings_for_user
    from ktem.index.file import FileIndex

    for index in application.index_manager.indices:
        if not isinstance(index, FileIndex):
            continue
        Source = index._resources["Source"]
        with Session(engine) as session:
            sources = session.execute(
                select(Source).where(Source.date_created < cutoff)
            ).scalars().all()
            expired = [
                {"id": item.id, "name": item.name, "path": item.path, "user": item.user}
                for item in sources
            ]
        for item in expired:
            pipeline = index.get_indexing_pipeline(
                app_settings_for_user(application, item["user"]), item["user"]
            )
            pipeline.route(Path(item["name"])).delete_file(item["id"])
            source_path = (index._resources["FileStoragePath"] / item["path"]).resolve()
            if source_path.parent == index._resources["FileStoragePath"].resolve():
                source_path.unlink(missing_ok=True)
            removed_files += 1
    return {"conversations": conversation_count, "files": removed_files}


async def retention_worker(get_application):
    while True:
        try:
            application = get_application()
            await asyncio.to_thread(cleanup_expired_data, application)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("定期清理过期知识库数据失败")
        await asyncio.sleep(24 * 60 * 60)
