"""Livello REST FastAPI per la piattaforma forense ``tir-tes``."""
from .server import create_app

__all__ = ["create_app"]
