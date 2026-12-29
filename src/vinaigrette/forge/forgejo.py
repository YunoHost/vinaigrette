#!/usr/bin/env python3

import logging
import os
from collections.abc import Iterable
from pathlib import Path
from typing import cast, final, override

import pyfj

from . import types


@final
class ForgejoForge(types.Forge):
    def __init__(self, url: str) -> None:
        self.token = os.environ.get("FORGEJO_TOKEN")
        if self.token is None:
            logging.error("Please pass FORGEJO_TOKEN environment variable!")
            raise SystemExit(1)

        self.client = pyfj.Forgejo(instance_url=url, token=self.token)

    @override
    def get_org(self, name: str) -> "ForgejoOrganization":
        return ForgejoOrganization(self.client, name)


@final
class ForgejoOrganization(types.ForgeOrganization):
    def __init__(self, client: pyfj.Forgejo, name: str) -> None:
        self.client = client
        self._name = name
        self.org = self.client.orgs.get(name)

    @override
    @property
    def name(self) -> str:
        return self._name

    @override
    def get_repo(self, name: str) -> "ForgejoRepository":
        return ForgejoRepository(self.client, self.org, name)


@final
class ForgejoRepository(types.ForgeRepository):
    def __init__(self, client: pyfj.Forgejo, org: pyfj.Organization, name: str) -> None:
        self.client = client
        self._owner_name = cast("str", org.name)
        self._name = name
        self.repo = self.client.repos.get(self._owner_name, self._name)

    @property
    @override
    def name(self) -> str:
        return self._name

    @override
    def commits(self, head: str) -> Iterable[types.Commit]:
        for commit in self.client.repos.commits.list(self._owner_name, self._name, sha=head):
            assert commit.sha is not None
            yield types.Commit(commit.sha)

    @override
    def tags(self) -> Iterable[types.Tag]:
        for tag in self.client.repos.tags.list(self._owner_name, self._name):
            assert tag.name is not None
            assert tag.commit is not None
            assert tag.commit.sha is not None
            yield types.Tag(tag.name, types.Commit(tag.commit.sha))

    @override
    def get_workflow_runs(self, event: str, head_sha: str | None = None) -> Iterable[types.WorkflowRun]:
        runs = self.client.repos.actions.runs.list(self._owner_name, self._name, event=[event], head_sha=head_sha)
        assert runs.workflow_runs is not None
        for run in runs.workflow_runs:
            yield types.WorkflowRun(
                run.title or "",
                run.workflow_id or "",
                run.id or -1,
                run.index_in_repo or -1,
                run.prettyref or "",
                run.html_url or "",
                run.status or "",
                "no conclusion",
                forge_run=run,
            )

    @override
    def workflow_run_has_error(self, run: types.WorkflowRun) -> str | None:
        if run.status == "success":
            return None
        return f"is {run.status}"

    @override
    def get_workflow_run_artifacts(self, run: types.WorkflowRun) -> Iterable[types.Artifact]:
        for artifact in self.client.repos.actions.runs.artifacts(self._owner_name, self._name, run.id):
            yield types.Artifact(artifact.name or "", artifact.expired or False, forge_artifact=artifact)

    @override
    def download_artifact(self, artifact: types.Artifact, path: Path) -> None:
        fj_artifact = cast("pyfj.ActionArtifact", artifact.forge_artifact)
        data = self.client.repos.actions.artifacts.download(self._owner_name, self._name, fj_artifact.id or -1)
        path.write_bytes(data)
