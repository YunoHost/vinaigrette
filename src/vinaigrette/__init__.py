#!/usr/bin/env python3

import argparse
import json
import logging
import os
import re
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


def set_base_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-v", "--verbose", default=0, action="count", help="Verbosity, can be used multiple times")

    parser.add_argument("-w", "--workdir", type=Path, required=True, help="Work directory (to extract the artifacts)")
    parser.add_argument("-r", "--repository", type=Path, help="Path to the Debian repository")


def get_github() -> github.Github:
    github_token = os.environ.get("GITHUB_TOKEN")

    if github_token is None:
        logging.error("Please pass GITHUB_TOKEN environment variable!")
        raise SystemExit(1)

    gh = github.Github(auth=github.Auth.Token(github_token), per_page=100)
    return gh


def webhook() -> None:
    parser = argparse.ArgumentParser("Run Vinaigrette from a Github Webhook call")
    set_base_args(parser)
    parser.add_argument("--webhook-file", type=Path, required=True, help="Path to the json file of the webhook request content")
    args = parser.parse_args()
    set_logging_level(args.verbose)

    workdir = cast("Path", args.workdir).resolve()
    repository = cast("Path | None", args.repository)
    webhook_file = cast("Path", args.webhook_file).resolve()
    del args

    try:
        webhook = json.load(webhook_file.open("r"))
        org_name = cast("str", webhook["repository"]["owner"]["login"])
        repo_name = cast("str", webhook["repository"]["name"])
        head = cast("str", webhook["workflow_run"]["head_branch"])
    except OSError as err:
        logging.error(f"Error accessing webhook content file: {err}")
        raise SystemExit(1) from None
    except json.JSONDecodeError as err:
        logging.error(f"Error reading webhook content file: {err}")
        raise SystemExit(1) from None
    except KeyError as err:
        logging.error(f"Could not find info in webhook content file: {err}")
        raise SystemExit(1) from None

    config = get_config()
    if org_name.lower() != config.projects.organization:
        logging.error(f"Invalid webhook organization: {org_name}")
        raise SystemExit(1) from None
    if repo_name.lower() not in config.projects.projects:
        logging.error(f"Invalid webhook repository: {repo_name}")
        raise SystemExit(1) from None

    org = get_github().get_organization(config.projects.organization)
    project = Project(org.get_repo(repo_name))
    logging.info(f"Received webhook for project {org_name}/{repo_name}, head {head}...")

    for debian_rel, debian_descr in config.debians.items():
        if re.match(debian_descr.version_re, head):
            logging.info(f"Matched Debian {debian_rel} for tag {head}.")
            branch = "testing"
            project.find_repo_tag_last_run(config.debians[debian_rel].version_re, tag_name=head)
            break

        if head == debian_descr.unstable_branch:
            logging.info(f"Matched Debian {debian_rel} unstable branch {head}.")
            branch = "unstable"
            project.find_repo_branch_last_run(config.debians[debian_rel].unstable_branch)
            break
    else:
        logging.error(f"Could not match any Debian release from head {head}! Aborting.")
        raise SystemExit(1)

    project.find_repo_tag_artifact()
    project.download_artifact(workdir)
    if repository:
        project.distribute_package(repository, branch=branch, debian_codename=debian_rel)


def main() -> None:
    parser = argparse.ArgumentParser()
    set_base_args(parser)
    parser.add_argument("-p", "--project", type=str, help="Project to handle, all if not specified")
    parser.add_argument("-t", "--tag", type=str, help="Git tag to use, for a single project")
    parser.add_argument("-u", "--unstable", action="store_true", help="Fetch builds for HEADs of dev branches")
    parser.add_argument("-b", "--branch", type=str, help="Debian branch (stable, testing, unstable)")
    parser.add_argument("-d", "--debian", type=str, required=True, help="Debian version (bookworm, trixie etc)")
    parser.add_argument("-y", "--yes", action="store_true", help="Reply yes to all questions")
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

    config = get_config()

    match config.projects.forge:
        case "github":
            org = get_github().get_organization(config.projects.organization)
        case _:
            raise RuntimeError(f"Unsupported forge {config.projects.forge}")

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
