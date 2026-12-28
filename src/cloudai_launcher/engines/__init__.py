"""Inference engine registry."""
from .adapters import ENGINES, get_engine, recommend_engine

__all__ = ["ENGINES", "get_engine", "recommend_engine"]
