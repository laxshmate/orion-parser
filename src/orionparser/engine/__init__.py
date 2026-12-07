"""Tri-View external engine (JSON-RPC 2.0 over stdio) on the C property graph."""
from .server import Server, main

__all__ = ["Server", "main"]
