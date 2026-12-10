from datetime import datetime

from sqlalchemy import Column, DateTime, String
from sqlmodel import Field, SQLModel

from ktem.db.engine import engine


class AccountRecovery(SQLModel, table=True):
    __tablename__ = "api_account_recovery"

    user_id: str = Field(primary_key=True, max_length=80)
    email: str | None = Field(default=None, sa_column=Column(String(254), unique=True, index=True))
    email_verified: bool = Field(default=False)
    pending_email: str | None = Field(default=None, max_length=254)
    verification_hash: str | None = Field(default=None, max_length=64)
    verification_expires: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    reset_hash: str | None = Field(default=None, max_length=64)
    reset_expires: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


AccountRecovery.__table__.create(engine, checkfirst=True)
