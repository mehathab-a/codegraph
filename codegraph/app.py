"""Ties the pieces together."""
import argparse
import json
import sys
from pathlib import Path

from .graph import GraphBuilder
from .layers import LayerClassifier
from .parsers import ParserFactory
from .scanner import RepoScanner
from .writer import ReportWriter


class CodeGraphApp:
    def __init__(self, root, out=None):
        self.root = root
        self.out = out or self.default_output()

    def default_output(self):
        out_dir = self.root / "codegraph_out"
        out_dir.mkdir(exist_ok=True)
        # the output has source code in it, keep it out of git
        (out_dir / ".gitignore").write_text("*\n")
        return out_dir / "codegraph.html"

    def load_overrides(self):
        config = self.root / "codegraph.json"
        return json.loads(config.read_text()).get("layers", {}) if config.exists() else {}

    def run(self):
        scanner = RepoScanner(self.root)
        classifier = LayerClassifier(self.load_overrides())
        parsers = ParserFactory()

        files = {}
        for source in scanner.scan():
            source.layer = classifier.classify(source.path, source.text)
            parsers.parse(source)
            files[source.path] = source
        self.drop_old_output(files)

        graph = GraphBuilder(files, self.root.name).build(scanner.skipped)
        writer = ReportWriter(self.out)
        writer.write(graph)
        writer.summary(files, graph)

    def drop_old_output(self, files):
        for previous in (self.out, self.out.with_suffix(".json")):
            if previous.is_relative_to(self.root):
                files.pop(previous.relative_to(self.root).as_posix(), None)

def ask_for_path():
    # strip quotes, dragging a folder into the terminal often adds them
    path = input("Project directory: ").strip().strip("\"'")
    if not path:
        sys.exit("no path given")
    return path

def main():
    parser = argparse.ArgumentParser(description="Layered code graph of a project")
    parser.add_argument("repo", nargs="?", help="project directory, asked for if left out")
    parser.add_argument("-o", "--out", help="output html file")
    args = parser.parse_args()

    root = Path(args.repo or ask_for_path()).expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"not a directory: {root}")
    out = Path(args.out).expanduser().resolve() if args.out else None
    CodeGraphApp(root, out).run()
