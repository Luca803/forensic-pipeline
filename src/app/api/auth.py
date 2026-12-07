"""Autenticazione API key / Bearer costante-nel-tempo per la REST API."""
from __future__ import annotations

import hmac
from typing import Iterable

from fastapi import Depends, HTTPException, Request, status


class ApiKeyAuth:
    """Dipendenza FastAPI per autenticazione Bearer o X-API-Key."""

    def __init__(self, api_keys: Iterable[str] | None = None, *, allow_unauthenticated: bool = False):
        self._keys = [k.strip() for k in (api_keys or ()) if k and k.strip()]
        self._allow_unauth = bool(allow_unauthenticated)

    def __call__(self, request: Request) -> None:
        if self._allow_unauth and not self._keys:
            return
        if not self._keys:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key non configurata sul server (accesso negato)",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token = None
        auth_hdr = request.headers.get("Authorization") or ""
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()
        if not token:
            token = (request.headers.get("X-API-Key") or "").strip()
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Credenziali mancanti (Bearer o X-API-Key)",
                headers={"WWW-Authenticate": "Bearer"},
            )
        matched = False
        for k in self._keys:
            if hmac.compare_digest(token.encode("utf-8"), k.encode("utf-8")):
                matched = True
        if not matched:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key non valida",
                headers={"WWW-Authenticate": "Bearer"},
            )


def get_auth_dependency(api_keys: Iterable[str] | None = None, *, allow_unauthenticated: bool = False):
    verifier = ApiKeyAuth(api_keys, allow_unauthenticated=allow_unauthenticated)
    return Depends(verifier)
