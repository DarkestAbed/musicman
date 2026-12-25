"""Shared dependencies for request handlers."""
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request

from .config import Settings
from .dataclient import DataClient
from .paths import Roots


@dataclass
class Deps:
    settings: Settings
    roots: Roots
    data: DataClient
    enricher: Any = None


def get_deps(request: Request) -> Deps:
    return request.app.state.deps


DepsDep = Annotated[Deps, Depends(get_deps)]
