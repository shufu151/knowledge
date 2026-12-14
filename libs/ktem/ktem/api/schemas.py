from typing import Literal

from pydantic import BaseModel, Field


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class RegisterCredentials(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=8, max_length=256)
    password_confirm: str = Field(min_length=8, max_length=256)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=50000)
    model: str | None = None
    reasoning: str | None = None
    language: str | None = Field(default=None, pattern="^(zh|en)$")
    citation: Literal["highlight", "inline", "off"] | None = None
    mindmap: bool | None = None
    scope: Literal["all", "select"] = "select"
    reranking_model: str | None = None
    file_ids: list[str] = Field(default_factory=list)


class VisibilityUpdate(BaseModel):
    visibility: str = Field(pattern="^(private|public)$")


class FileRename(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class ConversationRename(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class Preferences(BaseModel):
    retrieval_mode: Literal["hybrid", "vector", "text"] = "hybrid"
    num_retrieval: int = Field(default=10, ge=1, le=50)
    mmr: bool = False
    prioritize_table: bool = False
    use_reranking: bool = False
    use_llm_reranking: bool = False
    reranking_llm: str = ""
    language: Literal["zh", "en"] = "zh"
    reasoning: Literal["simple", "complex", "ReAct", "ReWOO"] = "simple"
    max_context_length: int = Field(default=32000, ge=256, le=128000)
    history_turns: int = Field(default=5, ge=1, le=50)
    citation: Literal["highlight", "inline", "off"] = "highlight"
    mindmap: bool = False
    chat_model: str = ""
    embedding_model: str = ""
    reranking_model: str = ""


class RetrievalFilters(BaseModel):
    scope: Literal["all", "select"] = "select"
    file_ids: list[str] = Field(default_factory=list)
    retrieval_mode: Literal["hybrid", "vector", "text"] | None = None
    num_retrieval: int | None = Field(default=None, ge=1, le=50)
    use_reranking: bool | None = None
    use_llm_reranking: bool | None = None
    reranking_model: str | None = None
    reranking_llm: str | None = None
    mmr: bool | None = None
    prioritize_table: bool | None = None
    web_search: bool = False
    web_urls: list[str] = Field(default_factory=list, max_length=5)
    answer_language: Literal["zh", "en"] | None = None
    citation: Literal["highlight", "inline", "off"] | None = None
    mindmap: bool | None = None


class AdvancedChatRequest(ChatRequest):
    filters: RetrievalFilters


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=8, max_length=256)
    password_confirm: str = Field(min_length=8, max_length=256)


class ModelCreate(BaseModel):
    kind: Literal["chat", "embedding", "reranking"]
    name: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=200)
    base_url: str = Field(default="", max_length=500)
    api_key: str = Field(min_length=1, max_length=500)
    is_default: bool = False


class PlatformSettings(BaseModel):
    retention_days: int = Field(default=0, ge=0, le=36500)


class EmailRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class EmailCode(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    code: str = Field(min_length=6, max_length=12)


class PasswordReset(EmailCode):
    password: str = Field(min_length=8, max_length=256)
    password_confirm: str = Field(min_length=8, max_length=256)


class EmailVerification(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    code: str = Field(min_length=6, max_length=12)


class AdminPasswordReset(BaseModel):
    password: str = Field(min_length=8, max_length=256)
