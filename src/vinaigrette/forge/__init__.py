#!/usr/bin/env python3

__all__ = ["Forge", "ForgeOrganization", "ForgeRepository"]

from .github import GithubForge
from .types import Forge, ForgeOrganization, ForgeRepository


def get_forge(type_: str, opts: dict[str, str]) -> Forge:
    match type_:
        case "github":
            return GithubForge()
        case _:
            raise RuntimeError(f"Unsupported forge type {type_}!")
