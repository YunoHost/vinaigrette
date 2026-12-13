#!/usr/bin/env python3

import argparse
import logging
import os
from pathlib import Path
from typing import cast

import colorlog
import github

from .config import get_config
from .project import Project


def confirm(message: str, *, skip: bool = False) -> bool:
    message = message.rstrip() + " "
    if skip:
        print(f"{message}-> Skipped by --yes")
        return True
    while True:
        match input(message).lower():
            case "y" | "yes":
                return True
            case "n" | "no":
                return False
            case _ as e:
                print(f"Invalid choice: '{e}'")


def set_logging_level(level: int) -> None:
    levels = [logging.INFO, logging.DEBUG]
    level = max(0, min(level, len(levels) - 1))
    logfmt = "%(log_color)s%(asctime)s %(levelname)-8s %(message)s"
    handler = logging.StreamHandler()
    handler.setFormatter(colorlog.ColoredFormatter(logfmt))
    logging.basicConfig(handlers=[handler], level=levels[level])


def main() -> None:
    env_token = os.environ.get("GITHUB_TOKEN", None)
    parser = argparse.ArgumentParser()
    parser.add_argument("-v", "--verbose", default=0, action="count", help="Verbosity, can be used multiple times")
    help_ = "Github Token, or export GITHUB_TOKEN"
    parser.add_argument("-g", "--github-token", required=env_token is None, default=env_token, help=help_)
    parser.add_argument("-p", "--project", type=str, help="Project to handle, all if not specified")
    parser.add_argument("-t", "--tag", type=str, help="Git tag to use, for a single project")
    parser.add_argument("-u", "--unstable", action="store_true", help="Fetch builds for HEADs of dev branches")
    parser.add_argument("-r", "--repository", type=Path, help="Path to the Debian repository")
    parser.add_argument("-b", "--branch", type=str, help="Debian branch (stable, testing, unstable)")
    parser.add_argument("-d", "--debian", type=str, required=True, help="Debian version (bookworm, trixie etc)")
    parser.add_argument("-y", "--yes", action="store_true", help="Reply yes to all questions")
    parser.add_argument("-w", "--workdir", type=Path, required=True, help="Work directory (to extract the artifacts)")
    args = parser.parse_args()
    set_logging_level(args.verbose)

    if args.tag and not args.project:
        parser.error("--tag is only valid when --project is passed!")
    if args.tag and args.unstable:
        parser.error("--tag and --unstable are incompatible!")

    workdir = cast("Path", args.workdir).resolve()
    repository = cast("Path | None", args.repository)
    branch = "unstable" if args.unstable else cast("str", args.branch)
    debian_rel = cast("str", args.debian)

    gh = github.Github(auth=github.Auth.Token(args.github_token), per_page=100)

    config = get_config()
    org = gh.get_organization(config.projects.organization)
    projects = [args.project] if args.project else config.projects.projects
    projects = [Project(org.get_repo(project)) for project in projects]

    for project in projects:
        if args.unstable:
            project.find_repo_branch_last_run(config.debians[debian_rel].unstable_branch)
        else:
            project.find_repo_tag_last_run(config.debians[debian_rel].version_re, tag_name=args.tag)
        project.find_repo_tag_artifact()

    if not confirm("OK to download found packages?", skip=args.yes):
        raise SystemExit(0)

    for project in projects:
        project.download_artifact(workdir)

    if not confirm("OK to distribute found packages?", skip=args.yes):
        raise SystemExit(0)

    if repository:
        for project in projects:
            project.distribute_package(repository, branch=branch, debian_codename=debian_rel)
