"""Finds the files in a project and reads them."""
import fnmatch
import os
import subprocess
from pathlib import Path

from .config import MAX_FILE_SIZE, SECRET_FILES, SKIP_DIRS
from .models import SourceFile


class RepoScanner:
    def __init__(self, root):
        self.root = root
        self.skipped = []

    def scan(self):
        for rel in self.list_files(self.root):
            path = self.root / rel
            reason = self.skip_reason(path)
            if reason:
                self.skipped.append([rel, reason])
                continue
            yield self.read(rel, path)

    def read(self, rel, path):
        text = path.read_bytes().decode("utf-8-sig", "replace").replace("\r\n", "\n")
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        return SourceFile(path=rel, ext=path.suffix.lower(), lines=lines)

    @staticmethod
    def list_files(root):
        # prefer git so .gitignore is respected
        try:
            cmd = ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"]
            output = subprocess.run(cmd, capture_output=True, check=True).stdout
            names = output.decode("utf-8", "replace").split("\0")
            files = [n for n in names if n and not SKIP_DIRS.intersection(Path(n).parts[:-1])]
            if files:
                return sorted(files)
        except (OSError, subprocess.CalledProcessError):
            pass

        files = []
        for folder, dirs, filenames in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for filename in filenames:
                files.append(Path(folder, filename).relative_to(root).as_posix())
        return sorted(files)

    @staticmethod
    def skip_reason(path):
        if any(fnmatch.fnmatch(path.name.lower(), p) for p in SECRET_FILES):
            return "possible secrets, not read"
        if path.is_symlink() or not path.is_file():
            return "symlink or missing"
        if path.stat().st_size > MAX_FILE_SIZE:
            return "larger than 1.5 MB"
        if b"\0" in path.read_bytes()[:8192]:
            return "binary"
        return None
