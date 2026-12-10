from starlette.types import ASGIApp, Receive, Scope, Send
from sqlmodel import Session, select

from ktem.db.engine import engine
from ktem.db.models import User


class UserContextMiddleware:
    """Resolve the signed session cookie to a database user for API requests."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/v1/"):
            state = scope.setdefault("state", {})
            state["user"] = None
            session_data = scope.get("session", {})
            user_id = session_data.get("user_id")
            if user_id:
                with Session(engine) as session:
                    state["user"] = session.execute(
                        select(User).where(User.id == user_id)
                    ).scalars().one_or_none()

        await self.app(scope, receive, send)
