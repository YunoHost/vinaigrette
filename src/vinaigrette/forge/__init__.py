#!/usr/bin/env python3


from typing import assert_never

from ..config import ForgejoConfig, GithubConfig
from .forgejo import ForgejoForge
from .github import GithubForge
from .types import Forge, ForgeOrganization, ForgeRepository

__all__ = ["Forge", "ForgeOrganization", "ForgeRepository"]


def get_forge(configuration: ForgejoConfig | GithubConfig) -> Forge:
    match configuration.type:
        case "github":
            return GithubForge()
        case "forgejo":
            return ForgejoForge(configuration.url)
        case _:
            assert_never()
