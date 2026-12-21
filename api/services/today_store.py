"""Disposable, atomic JSON checkpoints for local Dashboard calculations only."""
import hashlib
import json
import logging
import os
import tempfile
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from strategy.actions import frame_digest

logger = logging.getLogger("uvicorn.error")


@lru_cache(maxsize=1)
def _version():
    root = Path(__file__).resolve().parents[2]
    digest = hashlib.sha256(f"today-1:{pd.__version__}:{np.__version__}".encode())
    for folder in ("api", "analysis", "strategy", "utils", "data"):
        for path in sorted((root / folder).rglob("*.py")):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _scalar(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value).__name__)


class TodayStore:
    def __init__(self, database):
        db = Path(database).resolve()
        self.directory = db.parent / ".today-cache" / db.name

    def read(self, name, config, replay):
        try:
            path = self.directory / (name + ".json")
            checksum, raw = path.read_bytes().split(b"\n", 1)
            if checksum != hashlib.sha256(raw).hexdigest().encode():
                raise ValueError("checksum mismatch")
            data = json.loads(raw)
            if (data["version"] != _version() or data["section"] != name
                    or data["config"] != hashlib.sha256(config.encode()).hexdigest()):
                return None
            day = date.fromisoformat(data["day"])
            deps = {tuple(key): digest for key, digest in data["frames"]}
            if not deps:
                return None
            replay.restore(data["replay"])
            return day, deps, data["value"]
        except FileNotFoundError:
            return None
        except Exception as exc:
            logger.warning("Ignoring invalid Today cache %s: %s", name, exc)
            return None

    def write(self, name, config, day, frames, value, replay):
        try:
            payload = dict(section=name, version=_version(), day=day.isoformat(),
                           config=hashlib.sha256(config.encode()).hexdigest(),
                           frames=[(key, frame_digest(df)) for key, df in frames.items()],
                           value=value, replay=replay.snapshot(name))
            raw = json.dumps(payload, default=_scalar, allow_nan=False, ensure_ascii=False).encode()
            self.directory.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as out:
                temp = Path(out.name)
                try:
                    out.write(hashlib.sha256(raw).hexdigest().encode() + b"\n" + raw)
                    out.close()
                    os.replace(temp, self.directory / (name + ".json"))
                finally:
                    out.close()
                    temp.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("Unable to save Today cache %s: %s", name, exc)
