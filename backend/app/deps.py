from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.security import decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: int
    role: str


def get_pool(request: Request):
    return request.app.state.pool


def get_llm(request: Request):
    return request.app.state.llm


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    payload = decode_token(creds.credentials, settings.jwt_secret) if creds else None
    if not payload:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Session invalide ou expirée",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return CurrentUser(id=int(payload["sub"]), role=payload["role"])


def supervisor(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if user.role != "supervisor":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Réservé aux superviseurs")
    return user
