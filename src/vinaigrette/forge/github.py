#!/usr/bin/env python3

import logging
import os
from collections.abc import Iterable
from pathlib import Path
from typing import cast, final, override

import github
import github.Artifact
import github.Commit
import github.Organization
import github.Repository
import github.Tag
import github.WorkflowRun
import httpx2

from . import types


@final
class GithubForge(types.Forge):
    def __init__(self) -> None:
        self.token = os.environ.get("GITHUB_TOKEN")
        if self.token is None:
            logging.error("Please pass GITHUB_TOKEN environment variable!")
            raise SystemExit(1)

        self.gh = github.Github(auth=github.Auth.Token(self.token), per_page=100)

    @override
    def get_org(self, name: str) -> "GithubOrganization":
        return GithubOrganization(self, name)


@final
class GithubOrganization(types.ForgeOrganization):
    def __init__(self, forge: GithubForge, name: str) -> None:
        self.forge = forge
        self._name = name
        self.org = self.forge.gh.get_organization(name)

    @override
    @property
    def name(self) -> str:
        return self._name

    @override
    def get_repo(self, name: str) -> "GithubRepository":
        return GithubRepository(self, name)


@final
class GithubRepository(types.ForgeRepository):
    def __init__(self, org: GithubOrganization, name: str) -> None:
        self.org = org
        self._name = name
        self.repo = self.org.org.get_repo(name)

    @property
    @override
    def name(self) -> str:
        return self._name

    @override
    def commits(self, head: str) -> Iterable[types.Commit]:
        for commit in self.repo.get_commits(sha=head):
            yield types.Commit(commit.sha)

    @override
    def tags(self) -> Iterable[types.Tag]:
        for tag in self.repo.get_tags():
            yield types.Tag(tag.name, types.Commit(tag.commit.sha))

    @override
    def get_workflow_runs(self, event: str, head_sha: str | None = None) -> Iterable[types.WorkflowRun]:
        for run in self.repo.get_workflow_runs(event=event, head_sha=head_sha or github.Repository.NotSet):
            yield types.WorkflowRun(
                run.name,
                run.path,
                run.id,
                run.run_number,
                run.head_branch,
                run.html_url,
                run.status,
                run.conclusion,
                forge_run=run,
            )

    @override
    def workflow_run_has_error(self, run: types.WorkflowRun) -> str | None:
        run_state = cast("tuple[str, str | None]", (run.status, run.conclusion))
        if run_state == ("in_progress", None):
            return "is still running"
        if run_state != ("completed", "success"):
            return "was not successful"
        return None

    @override
    def get_workflow_run_artifacts(self, run: types.WorkflowRun) -> Iterable[types.Artifact]:
        gh_run = cast("github.WorkflowRun.WorkflowRun", run.forge_run)
        for artifact in gh_run.get_artifacts():
            yield types.Artifact(artifact.name, artifact.expired, artifact)

    @override
    def download_artifact(self, artifact: types.Artifact, path: Path) -> None:
        gh_artifact = cast("github.Artifact.Artifact", artifact.forge_artifact)
        headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {self.org.forge.token}"}
        url = gh_artifact.archive_download_url

        with httpx2.stream("GET", url, headers=headers, follow_redirects=True) as response:
            response.raise_for_status()
            with path.open("wb") as stream:
                for chunk in response.iter_bytes(chunk_size=8192):
                    stream.write(chunk)

    # def action_run_status(self, run: github.WorkflowRun.WorkflowRun) -> str | None:
    #     run_state = cast("tuple[str, str | None]", (run.status, run.conclusion))
    #     # msg = f"run '{run.name}' is {run.status} ({run.conclusion}), see {run.html_url}"
    #     # logging.info(msg)
    #     if run_state == ("in_progress", None):
    #         return f"workflow run {run.id} is still running!"
    #     if run_state != ("completed", "success"):
    #         return f"workflow run {run.id} was not successful!"
    #     return None
