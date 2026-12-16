"""Encrypt provider credentials before writing model specs to SQL."""

import base64
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
from secrets import token_urlsafe

from cryptography.fernet import Fernet, InvalidToken
from decouple import config
from theflow.settings import settings

PREFIX = "enc:v1:"
SECRET_FIELDS = {"api_key", "openai_api_key", "cohere_api_key", "google_api_key", "voyage_api_key"}


def _fernet():
    configured = config("KH_SECRET_ENCRYPTION_KEY", default="")
    if configured:
        material = configured.encode("utf-8")
    else:
        secret_path = Path(settings.KH_APP_DATA_DIR) / "api-session.secret"
        secret_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with secret_path.open("x", encoding="utf-8") as stream:
                stream.write(token_urlsafe(48))
            if os.name == "posix":
                secret_path.chmod(0o600)
        except FileExistsError:
            pass
        material = secret_path.read_bytes().strip()
    key = base64.urlsafe_b64encode(sha256(b"kangshang-model-secrets-v1:" + material).digest())
    return Fernet(key)


def protect_spec(spec: dict) -> dict:
    result = deepcopy(spec)
    cipher = _fernet()
    for field, value in result.items():
        if field in SECRET_FIELDS and isinstance(value, str) and value and not value.startswith(PREFIX):
            result[field] = PREFIX + cipher.encrypt(value.encode("utf-8")).decode("ascii")
    return result


def reveal_spec(spec: dict) -> dict:
    result = deepcopy(spec)
    cipher = _fernet()
    for field, value in result.items():
        if field not in SECRET_FIELDS or not isinstance(value, str) or not value.startswith(PREFIX):
            continue
        try:
            result[field] = cipher.decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as error:
            raise RuntimeError(
                "模型密钥无法解密。请确认 KH_SECRET_ENCRYPTION_KEY 或 api-session.secret 与配置模型时一致。"
            ) from error
    return result


def public_spec(spec: dict) -> dict:
    result = deepcopy(spec)
    for field in SECRET_FIELDS:
        if field in result:
            result[field] = ""
    return result


def protect_mcp_config(config_data: dict) -> dict:
    result = deepcopy(config_data)
    cipher = _fernet()
    environment = result.get("env")
    if isinstance(environment, dict):
        result["env"] = {
            name: PREFIX + cipher.encrypt(str(value).encode("utf-8")).decode("ascii")
            if value and not str(value).startswith(PREFIX) else value
            for name, value in environment.items()
        }
    url = result.get("url")
    if isinstance(url, str) and url and not url.startswith(PREFIX):
        result["url"] = PREFIX + cipher.encrypt(url.encode("utf-8")).decode("ascii")
    return result


def reveal_mcp_config(config_data: dict) -> dict:
    result = deepcopy(config_data)
    cipher = _fernet()

    def reveal(value):
        if not isinstance(value, str) or not value.startswith(PREFIX):
            return value
        try:
            return cipher.decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as error:
            raise RuntimeError(
                "MCP 密钥无法解密。请确认加密密钥与配置服务时一致。"
            ) from error

    environment = result.get("env")
    if isinstance(environment, dict):
        result["env"] = {name: reveal(value) for name, value in environment.items()}
    if "url" in result:
        result["url"] = reveal(result["url"])
    return result


def public_mcp_config(config_data: dict) -> dict:
    result = deepcopy(config_data)
    if isinstance(result.get("env"), dict):
        result["env"] = {name: "" for name in result["env"]}
    if "url" in result:
        result["url"] = ""
    return result
