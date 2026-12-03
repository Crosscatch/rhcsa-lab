import contextlib
import fcntl
import json
import os
import uuid
from pathlib import Path
from tempfile import NamedTemporaryFile

from .model import ROOT


class State:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get("RHCSA_STATE_DIR", ROOT / ".lab")).absolute()
        self.private = self.root / "private"
        self.images = self.root / "images"
        self.file = self.private / "manifest.json"

    def initialize(self):
        self.root.mkdir(mode=0o711, parents=True, exist_ok=True)
        self.private.mkdir(mode=0o700, exist_ok=True)
        self.images.mkdir(mode=0o711, exist_ok=True)
        for path in (self.root, self.private, self.images):
            stat = path.lstat()
            if path.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o022:
                raise RuntimeError(f"Unsafe state directory: {path}")
        if self.private.stat().st_mode & 0o077:
            raise RuntimeError("Private state must have mode 0700")

    @contextlib.contextmanager
    def locked(self):
        self.initialize()
        with (self.private / "manage.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def read(self):
        return json.loads(self.file.read_text())

    def write(self, data):
        with NamedTemporaryFile(mode="w", dir=self.private, delete=False) as out:
            json.dump(data, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, self.file)

    def begin(self, fingerprint):
        if self.file.exists():
            record = self.read()
            if record["config"] != fingerprint:
                raise RuntimeError("Topology changed. Restore the original config or uninstall the owned lab first.")
            return record
        record = dict(owner=str(uuid.uuid4()), config=fingerprint, files=[], ready=[],
                      generation={}, pending={})
        self.write(record)
        return record

    def reserve(self, record, name):
        path = self.path(name)
        if name not in record["files"]:
            if path.exists() or path.is_symlink():
                raise RuntimeError(f"Refusing to replace existing file {path}")
            record["files"].append(name)
            self.write(record)
        return path

    def path(self, name):
        if Path(name).name != name or name in ("", ".", ".."):
            raise ValueError("Invalid image name")
        path = self.images / name
        if path.is_symlink():
            raise RuntimeError(f"Unexpected symbolic link {path}")
        return path
