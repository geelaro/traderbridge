"""Read a local tree or a single immutable snapshot via GitHub GETs."""
import base64
import logging
from pathlib import Path
import re

import requests

from briefing_sync.runtime import Rejected, check, credential

LIMIT = 2_000_000
logger = logging.getLogger("briefing_sync")


class GitHubSession(requests.Session):
    """Use only the explicitly selected proxy and never load credentials from netrc."""

    def __init__(self, *, timeout, proxy=None):
        super().__init__()
        self.trust_env = False
        self.timeout = timeout
        if proxy:
            self.proxies["https"] = proxy


class GitHubReadError(Rejected):
    """Retain only safe diagnostics and the receiver's retryable error code."""

    def __init__(self, stage, response):
        super().__init__("github_unavailable")
        self.stage = stage
        self.status = response.status_code
        self.limited = self.status == 429 or (self.status == 403 and (
            response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers))


def snapshot(config, client, *, stopped=lambda: False, token=None):
    roots = ("briefings/", "archive/") if config.get("allow_archive") is True else ("briefings/",)
    repo = config.get("repository")
    if repo is None:
        root = Path(config["directory"])
        folders = [root / name for name in roots if (root / name).exists()]
        check(root.is_absolute() and folders and all(f.is_dir() and not f.is_symlink() for f in folders),
              "invalid_directory")

        def read(name):
            path = root / name
            folder = root / name.split("/")[0]
            check(path.resolve().is_relative_to(folder.resolve()) and not path.is_symlink()
                  and path.is_file() and path.stat().st_size <= LIMIT, "invalid_file")
            return path.read_bytes()

        return {p.relative_to(root).as_posix() for folder in folders for p in folder.rglob("*.json")}, read

    check("directory" not in config and re.fullmatch(r"[\w-]+/[\w.-]+", repo)
          and repo.split("/")[1] not in (".", ".."), "invalid_repository")
    if token is None:
        token = credential("BRIEFING_GITHUB_TOKEN")
    check(bool(token), "missing_credential")

    def get(stage, endpoint):
        check(not stopped(), "stopped")
        response = client.get(f"https://api.github.com/repos/{repo}{endpoint}",
                              headers={"Authorization": f"Bearer {token}"},
                              timeout=client.timeout, allow_redirects=False)
        if response.status_code != 200:
            error = GitHubReadError(stage, response)
            logger.warning("briefing_sync github_unavailable", extra={
                "stage": stage, "status": error.status, "rate_limited": error.limited})
            raise error
        return response.json()

    info = get("repository", "")
    check(info["private"] is True and info["full_name"].lower() == repo.lower()
          and info["id"] == config["repository_id"], "unauthorized_repository")
    tree = get("tree", "/git/trees/HEAD?recursive=1")
    check(tree["truncated"] is False, "truncated_tree")
    files = {entry["path"]: entry for entry in tree["tree"]
             if entry["path"].startswith(roots) and entry["path"].endswith(".json")}

    def read(name):
        entry = files[name]
        check(entry["mode"] == "100644" and entry["size"] <= LIMIT
              and re.fullmatch("[a-f0-9]{40}", entry["sha"]), "invalid_blob")
        blob = get("blob", "/git/blobs/" + entry["sha"])
        check(blob["encoding"] == "base64" and blob["sha"] == entry["sha"], "invalid_blob")
        data = base64.b64decode(blob["content"].replace("\n", ""), validate=True)
        check(len(data) == entry["size"], "truncated_blob")
        return data

    return set(files), read
