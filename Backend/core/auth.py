import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import httpx
from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from core.config import (
    SUPABASE_URL,
    SUPABASE_ANON_KEY,
    SUPABASE_SERVICE_ROLE_KEY,
    SUPABASE_JWT_SECRET,
)
from core.database import db_get_one, db_patch

security = HTTPBearer()

SDK_TOKEN_PREFIX = "ros_live_"


def hash_sdk_token(raw_token: str) -> str:
    """Computes deterministic SHA-256 hex digest of an SDK API token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _mint_supabase_rls_jwt(user_id: str, email: str = "") -> Optional[str]:
    """
    Mints a short-lived HS256 Supabase JWT so PostgREST enforces RLS for scoped SDK tokens.
    Returns None if SUPABASE_JWT_SECRET is not configured.
    """
    if not SUPABASE_JWT_SECRET:
        return None
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "aud": "authenticated",
        "exp": now + 300,
        "iat": now,
        "sub": user_id,
        "email": email,
        "role": "authenticated",
    }
    h_enc = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_enc = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_enc}.{p_enc}".encode("ascii")
    sig = hmac.new(SUPABASE_JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_enc}.{p_enc}.{_b64url(sig)}"


async def _authenticate_sdk_token(raw_token: str) -> Dict[str, Any]:
    """Validates a `ros_live_...` SDK API key against `public.sdk_tokens`."""
    if not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=503,
            detail="SDK token verification requires SUPABASE_SERVICE_ROLE_KEY on the server.",
        )

    token_digest = hash_sdk_token(raw_token)
    record = await db_get_one(
        "sdk_tokens",
        SUPABASE_SERVICE_ROLE_KEY,
        {
            "token_hash": f"eq.{token_digest}",
            "revoked_at": "is.null",
        },
    )
    if not record:
        raise HTTPException(status_code=401, detail="Invalid or revoked SDK token")

    expires_at = record.get("expires_at")
    if expires_at:
        try:
            exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            if exp_dt <= datetime.now(timezone.utc):
                raise HTTPException(status_code=401, detail="SDK token has expired")
        except HTTPException:
            raise
        except Exception:
            pass

    user_id = record["user_id"]

    # Best-effort update of last_used_at
    await db_patch(
        "sdk_tokens",
        SUPABASE_SERVICE_ROLE_KEY,
        {"id": f"eq.{record['id']}"},
        {"last_used_at": datetime.now(timezone.utc).isoformat()},
    )

    # Fetch user metadata via Supabase Admin API if available
    user_obj: Dict[str, Any] = {"id": user_id, "email": "", "user_metadata": {}}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{SUPABASE_URL}/auth/v1/admin/users/{user_id}",
                headers={
                    "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
                    "apikey": SUPABASE_SERVICE_ROLE_KEY,
                },
            )
            if resp.status_code == 200:
                user_obj = resp.json()
    except Exception:
        pass

    rls_jwt = _mint_supabase_rls_jwt(user_id, user_obj.get("email", ""))
    user_obj["_token"] = rls_jwt or SUPABASE_SERVICE_ROLE_KEY
    user_obj["_auth_type"] = "sdk_token"
    user_obj["_sdk_token_id"] = record["id"]
    user_obj["_scopes"] = record.get("scopes") or ["tracking:write", "datasets:write", "experiments:write"]
    return user_obj


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Security(security),
):
    """
    Validates either a Supabase Auth JWT (browser/legacy) or a scoped `ros_live_...` SDK token.
    """
    token = credentials.credentials.strip()

    if token.startswith(SDK_TOKEN_PREFIX):
        return await _authenticate_sdk_token(token)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{SUPABASE_URL}/auth/v1/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "apikey": SUPABASE_ANON_KEY,
                },
            )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Auth verification unavailable: {exc}")

    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    user = resp.json()
    user["_token"] = token
    user["_auth_type"] = "jwt"
    return user


async def require_user_jwt(user: dict = Depends(get_current_user)) -> dict:
    """Requires an interactive user JWT (blocks scoped SDK tokens from minting/revoking keys)."""
    if user.get("_auth_type") == "sdk_token":
        raise HTTPException(
            status_code=403,
            detail="This action requires an interactive user session, not an SDK token.",
        )
    return user
