from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.deps import CurrentUser, current_user, get_pool, supervisor
from app.security import create_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(min_length=8, max_length=72)  # bcrypt limit


class NewUser(Credentials):
    role: str = Field(default="agent", pattern="^(agent|supervisor)$")


class Session(BaseModel):
    token: str
    role: str
    email: str


@router.post("/login")
async def login(
    body: Credentials, pool=Depends(get_pool), settings: Settings = Depends(get_settings)
) -> Session:
    async with pool.connection() as conn:
        user = await (
            await conn.execute(
                "SELECT id, email, password_hash, role FROM users WHERE email = %s",
                (body.email.lower(),),
            )
        ).fetchone()
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email ou mot de passe incorrect")
    token = create_token(user["id"], user["role"], settings.jwt_secret, settings.jwt_hours)
    return Session(token=token, role=user["role"], email=user["email"])


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: NewUser, pool=Depends(get_pool), _: CurrentUser = Depends(supervisor)
) -> dict:
    """Accounts are created by a supervisor: no open self-registration."""
    try:
        async with pool.connection() as conn:
            row = await (
                await conn.execute(
                    "INSERT INTO users (email, password_hash, role) VALUES (%s, %s, %s) "
                    "RETURNING id",
                    (body.email.lower(), hash_password(body.password), body.role),
                )
            ).fetchone()
    except UniqueViolation as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cet email existe déjà") from exc
    return {"id": row["id"], "email": body.email.lower(), "role": body.role}


@router.get("/me")
async def me(user: CurrentUser = Depends(current_user), pool=Depends(get_pool)) -> dict:
    async with pool.connection() as conn:
        row = await (
            await conn.execute("SELECT id, email, role FROM users WHERE id = %s", (user.id,))
        ).fetchone()
    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Utilisateur supprimé")
    return row


async def ensure_admin(pool, email: str, password: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO users (email, password_hash, role) VALUES (%s, %s, 'supervisor') "
            "ON CONFLICT (email) DO NOTHING",
            (email.lower(), hash_password(password)),
        )
