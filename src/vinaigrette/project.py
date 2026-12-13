#!/usr/bin/env python3

import logging
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import cast

import github.Artifact
import github.Commit
import github.Repository
import github.Tag
import github.WorkflowRun
import packaging.version
import requests


class Project:
    def __init__(self, repo: github.Repository.Repository) -> None:
        self.repo = repo
        self.name = self.repo.name
        self.ci_run: github.WorkflowRun.WorkflowRun | None = None
        self.tag: github.Tag.Tag | None = None
        self.artifact: github.Artifact.Artifact | None = None
        self.extract_dir: Path | None = None

    @staticmethod
    def _sanitize_tag(tag: str) -> str:
        return tag.replace("testing", "rc").replace("beta1.", "rc1")

    def repo_find_last_tag(self, version_re: str) -> github.Tag.Tag | None:
        tags = {
            packaging.version.Version(self._sanitize_tag(match.group(1))): tag
            for tag in self.repo.get_tags()
            if (match := re.match(version_re, tag.name)) is not None
        }
        return tags.get(max(tags, default=None))

    def repo_commit_last_run(self, commit: github.Commit.Commit, head: str) -> github.WorkflowRun.WorkflowRun | None:
        runs = {
            run.run_number: run
            for run in self.repo.get_workflow_runs(event="push", head_sha=commit.sha)
            if run.head_branch == head and Path(run.path).name == "build.yml"
        }
        return runs.get(max(runs, default=None))

    def find_repo_tag_last_run(self, version_re: str, *, tag_name: str | None) -> None:
        regex = version_re if tag_name is None else rf"^{tag_name}$"
        if (tag := self.repo_find_last_tag(regex)) is None:
            msg = f"{self.name}: No tag {tag_name} was found matching '{regex}'!"
            raise RuntimeError(msg)
        logging.info(f"{self.name}: Found matching tag {tag.name} (commit is {tag.commit.sha})")

        if (tag_run := self.repo_commit_last_run(tag.commit, tag.name)) is None:
            msg = f"{self.name}: no workflow run found for tag {tag.name}"
            raise RuntimeError(msg)
        if (msg := self.ci_run_is_valid(tag_run)) is not None:
            raise RuntimeError(msg)
        self.ci_run = tag_run

    def find_repo_branch_last_run(self, branch_name: str) -> None:
        logging.info(f"{self.name}: Searching for a CI run for branch {branch_name}...")
        for it, commit in enumerate(self.repo.get_commits(sha=branch_name)):
            logging.debug(f"Searching for a CI run for commit {commit.sha}...")
            if (run := self.repo_commit_last_run(commit, branch_name)) is None:
                msg = "Could not find a CI run!"
            elif (msg := self.ci_run_is_valid(run)) is None:
                logging.info(f"{self.name}: Found branch commit with CI run: {commit.sha}")
                self.ci_run = run
                return
            logging.warning(f"{self.name}: Branch {branch_name} commit {commit.sha} was skipped: {msg}")
            if it >= 2:
                raise RuntimeError(f"{self.name}: Could not find a commit with a valid CI run!")

    def ci_run_is_valid(self, run: github.WorkflowRun.WorkflowRun) -> str | None:
        run_state = cast("tuple[str, str | None]", (run.status, run.conclusion))
        msg = f"{self.name}: run '{run.name}' is {run.status} ({run.conclusion}), see {run.html_url}"
        logging.info(msg)
        if run_state == ("in_progress", None):
            return f"{self.name}: workflow run {run.id} is still running!"
        if run_state != ("completed", "success"):
            return f"{self.name}: workflow run {run.id} was not successful!"
        return None

    def find_repo_tag_artifact(self) -> None:
        def artifact_filter(artifact: github.Artifact.Artifact) -> bool:
            if artifact.expired:
                logging.warning(f"{self.name}: artifact {artifact.name} has expired")
            return not artifact.expired

        assert self.ci_run is not None
        artifacts = list(filter(artifact_filter, self.ci_run.get_artifacts()))

        if len(artifacts) != 1:
            msg = f"{self.name}: workflow run {self.ci_run.id} should have one artifact, has {len(artifacts)}!"
            raise RuntimeError(msg)
        self.artifact = artifacts[0]
        logging.info(f"{self.name}: Found artifact: {self.artifact.name}")

    def download_artifact(self, workdir: Path) -> None:
        assert self.artifact is not None
        auth = self.repo.requester.auth
        assert auth is not None
        logging.info(f"{self.name}: Downloading artifact {self.artifact.name}...")
        headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {auth.token}"}
        response = requests.get(self.artifact.archive_download_url, headers=headers, timeout=30)
        response.raise_for_status()
        zip_path = workdir / Path(self.artifact.name).name
        zip_path.write_bytes(response.content)
        self.extract_dir = workdir / self.name
        logging.info(f"Extracting artifacts to {self.extract_dir}...")
        if self.extract_dir.exists():
            shutil.rmtree(self.extract_dir)
        # TODO: check filenames and avoid zipbomb
        zipfile.ZipFile(zip_path, "r").extractall(self.extract_dir)
        zip_path.unlink()

    def distribute_package(self, repository: Path, *, branch: str, debian_codename: str) -> None:
        assert self.extract_dir is not None
        if len(changes_files := list(self.extract_dir.glob("*.changes"))) != 1:
            msg = f"{self.name}: Artifacts should contain one and only one .changes file. has {len(changes_files)}!"
            raise RuntimeError(msg)
        changes_file = changes_files[0]
        logging.info(f"{self.name}: Distributing package to {repository} for Debian {debian_codename} {branch}...")

        cmd = [
            "reprepro",
            "--waitforlock",
            "6",
            "--basedir",
            repository,
            "--component",
            branch,
            "include",
            debian_codename,
            changes_file,
        ]
        subprocess.check_call(cmd)
