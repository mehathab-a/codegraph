"""Finds the files in a project and reads them."""
import fnmatch
import os
import subprocess
from pathlib import Path

from .config import MAX_FILE_SIZE, SECRET_FILES, SKIP_DIRS
from .models import SourceFile


class RepoScanner:
    def __init__(self, root, exclude_globs=None, extra_skip_dirs=None, max_file_size=None):
        self.root = Path(root)
        self.skipped = []
        self.exclude_globs = list(exclude_globs or [])
        self.extra_skip_dirs = set(extra_skip_dirs or [])
        self.max_file_size = max_file_size or MAX_FILE_SIZE

    def scan(self):
        for rel in self.list_files(self.root):
            if self.is_excluded(rel):
                self.skipped.append([rel, "excluded by codegraph.json"])
                continue
            path = self.root / rel
            reason = self.skip_reason(path)
            if reason:
                self.skipped.append([rel, reason])
                continue
            try:
                yield self.read(rel, path)
            except OSError as exc:
                self.skipped.append([rel, f"unreadable: {exc.__class__.__name__}"])

    def is_excluded(self, rel):
        parts = Path(rel).parts[:-1]
        if SKIP_DIRS.intersection(parts) or self.extra_skip_dirs.intersection(parts):
            return True
        name = Path(rel).name
        return any(
            fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(name, pattern)
            for pattern in self.exclude_globs
        )

    def read(self, rel, path):
        data = path.read_bytes()
        text = data.decode("utf-8-sig", "replace").replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        return SourceFile(path=rel, ext=path.suffix.lower(), lines=lines)

    @classmethod
    def list_files(cls, root):
        # prefer git so .gitignore is respected
        try:
            cmd = ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"]
            result = subprocess.run(cmd, capture_output=True, check=True)
            names = result.stdout.decode("utf-8", "replace").split("\0")
            files = []
            for name in names:
                if not name:
                    continue
                if SKIP_DIRS.intersection(Path(name).parts[:-1]):
                    continue
                if (root / name).is_file():
                    files.append(name)
            # git succeeded: trust it even when the result is empty
            return sorted(files)
        except (OSError, subprocess.CalledProcessError):
            pass

        files = []
        for folder, dirs, filenames in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for filename in filenames:
                files.append(Path(folder, filename).relative_to(root).as_posix())
        return sorted(files)

    def skip_reason(self, path):
        try:
            if any(fnmatch.fnmatch(path.name.lower(), p) for p in SECRET_FILES):
                return "possible secrets, not read"
            if path.is_symlink() or not path.is_file():
                return "symlink or missing"
            if path.stat().st_size > self.max_file_size:
                return f"larger than {self.max_file_size // 1000} KB"
            with path.open("rb") as handle:
                if b"\0" in handle.read(8192):
                    return "binary"
        except OSError as exc:
            return f"unreadable: {exc.__class__.__name__}"
        return None
