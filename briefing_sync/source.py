"""Read a local tree or a single immutable snapshot via GitHub GETs."""
import base64
from pathlib import Path
import re

from briefing_sync.runtime import check, credential

LIMIT = 2_000_000


def snapshot(config, client, *, stopped=lambda: False, token=None):
    repo = config.get("repository")
    if repo is None:
        root = Path(config["directory"])
        folder = root / "briefings"
        check(root.is_absolute() and folder.is_dir() and not folder.is_symlink(), "invalid_directory")

        def read(name):
            path = root / name
            check(path.resolve().is_relative_to(folder.resolve()) and not path.is_symlink()
                  and path.is_file() and path.stat().st_size <= LIMIT, "invalid_file")
            return path.read_bytes()

        return {p.relative_to(root).as_posix() for p in folder.rglob("*.json")}, read

    check("directory" not in config and re.fullmatch(r"[\w-]+/[\w.-]+", repo)
          and repo.split("/")[1] not in (".", ".."), "invalid_repository")
    if token is None:
        token = credential("BRIEFING_GITHUB_TOKEN")
    check(bool(token), "missing_credential")

    def get(endpoint):
        check(not stopped(), "stopped")
        response = client.get(f"https://api.github.com/repos/{repo}{endpoint}",
                              headers={"Authorization": f"Bearer {token}"}, follow_redirects=False)
        check(response.status_code == 200, "github_unavailable")
        return response.json()

    info = get("")
    check(info["private"] is True and info["full_name"].lower() == repo.lower()
          and info["id"] == config["repository_id"], "unauthorized_repository")
    tree = get("/git/trees/HEAD?recursive=1")
    check(tree["truncated"] is False, "truncated_tree")
    files = {entry["path"]: entry for entry in tree["tree"]
             if entry["path"].startswith("briefings/") and entry["path"].endswith(".json")}

    def read(name):
        entry = files[name]
        check(entry["mode"] == "100644" and entry["size"] <= LIMIT
              and re.fullmatch("[a-f0-9]{40}", entry["sha"]), "invalid_blob")
        blob = get("/git/blobs/" + entry["sha"])
        check(blob["encoding"] == "base64" and blob["sha"] == entry["sha"], "invalid_blob")
        data = base64.b64decode(blob["content"].replace("\n", ""), validate=True)
        check(len(data) == entry["size"], "truncated_blob")
        return data

    return set(files), read
