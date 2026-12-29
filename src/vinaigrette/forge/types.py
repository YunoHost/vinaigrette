import abc
import dataclasses
from collections.abc import Iterable
from pathlib import Path
from typing import Any


@dataclasses.dataclass
class Commit:
    sha: str


@dataclasses.dataclass
class Tag:
    name: str
    commit: Commit


@dataclasses.dataclass
class WorkflowRun:
    name: str
    path: str
    id: int
    run_number: int
    head_branch: str

    html_url: str
    status: str
    conclusion: str

    forge_run: Any


@dataclasses.dataclass
class Artifact:
    name: str
    expired: bool
    forge_artifact: Any


class ForgeRepository(abc.ABC):
    @property
    @abc.abstractmethod
    def name(self) -> str: ...

    @abc.abstractmethod
    def commits(self, head: str) -> Iterable[Commit]: ...

    @abc.abstractmethod
    def tags(self) -> Iterable[Tag]: ...

    @abc.abstractmethod
    def get_workflow_runs(self, event: str, head_sha: str | None = None) -> Iterable[WorkflowRun]: ...

    @abc.abstractmethod
    def workflow_run_has_error(self, run: WorkflowRun) -> str | None: ...

    @abc.abstractmethod
    def get_workflow_run_artifacts(self, run: WorkflowRun) -> Iterable[Artifact]: ...

    @abc.abstractmethod
    def download_artifact(self, artifact: Artifact, path: Path) -> None: ...


class ForgeOrganization(abc.ABC):
    @property
    @abc.abstractmethod
    def name(self) -> str: ...

    @abc.abstractmethod
    def get_repo(self, name: str) -> ForgeRepository: ...


class Forge(abc.ABC):
    @abc.abstractmethod
    def __init__(self) -> None: ...

    @abc.abstractmethod
    def get_org(self, name: str) -> ForgeOrganization: ...
