"""Ties the pieces together."""
import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import SKIP_DIRS, VERSION
from .graph import GraphBuilder
from .layers import LayerClassifier
from .parsers import ParserFactory
from .scanner import RepoScanner
from .writer import ReportWriter


class CodeGraphApp:
    def __init__(self, root, out=None, include_code=True, force=False, quiet=False):
        self.root = Path(root).expanduser().resolve()
        self.out = Path(out).expanduser().resolve() if out else self.default_output()
        if self.out.suffix.lower() not in (".html", ".htm"):
            raise ValueError("output file must end with .html or .htm")
        self.include_code = include_code
        self.force = force
        self.quiet = quiet

    def default_output(self):
        out_dir = self.root / "codegraph_out"
        out_dir.mkdir(exist_ok=True)
        # the output has source code in it, keep it out of git
        gitignore = out_dir / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text("*\n")
        return out_dir / "codegraph.html"

    def load_config(self):
        config = self.root / "codegraph.json"
        if not config.exists():
            return {}
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid {config.name} at line {exc.lineno}: {exc.msg}") from exc
        except OSError as exc:
            raise ValueError(f"could not read {config.name}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{config.name} must contain a JSON object")
        layers = data.get("layers", {})
        if not isinstance(layers, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in layers.items()):
            raise ValueError(f"{config.name}: 'layers' must map path patterns to layer names")
        exclude = data.get("exclude", [])
        if not isinstance(exclude, list) or not all(isinstance(x, str) for x in exclude):
            raise ValueError(f"{config.name}: 'exclude' must be a list of path patterns")
        aliases = data.get("aliases", {})
        if not isinstance(aliases, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                   for k, v in aliases.items()):
            raise ValueError(f"{config.name}: 'aliases' must map names to paths")
        max_file_size = data.get("max_file_size")
        if max_file_size is not None and (not isinstance(max_file_size, int) or max_file_size <= 0):
            raise ValueError(f"{config.name}: 'max_file_size' must be a positive integer")
        return {
            "layers": layers, "exclude": exclude, "aliases": aliases,
            "max_file_size": max_file_size,
        }

    def read_sources(self, config, extra_excludes=None):
        scanner = RepoScanner(
            self.root,
            exclude_globs=list(config.get("exclude", [])) + list(extra_excludes or []),
            max_file_size=config.get("max_file_size"),
        )
        classifier = LayerClassifier(config.get("layers", {}))
        parsers = ParserFactory()

        files = {}
        for source in scanner.scan():
            source.layer = classifier.classify(source.path, source.text)
            parsers.parse(source)
            files[source.path] = source
        self.drop_old_output(files)
        return files, scanner

    def run(self, extra_excludes=None):
        config = self.load_config()
        files, scanner = self.read_sources(config, extra_excludes)
        self.check_output_safety(files)

        graph = GraphBuilder(
            files, self.root.name,
            include_code=self.include_code,
            aliases=config.get("aliases"),
        ).build(scanner.skipped)
        graph["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        graph["repo_path"] = str(self.root)
        writer = ReportWriter(self.out)
        writer.write(graph)
        if not self.quiet:
            writer.summary(files, graph)
        return graph

    def check_output_safety(self, files):
        out_paths = {self.out.resolve(), self.out.with_suffix(".json").resolve()}
        for rel in files:
            source_path = (self.root / rel).resolve()
            if source_path in out_paths:
                raise ValueError(
                    f"refusing to overwrite source file: {source_path} "
                    "(choose an output path outside the scanned files)"
                )
        config_path = (self.root / "codegraph.json").resolve()
        if config_path in out_paths:
            raise ValueError(f"refusing to overwrite config file: {config_path}")
        if self.force:
            return
        if self.out.exists() and not ReportWriter.is_generated_html(self.out):
            raise ValueError(
                f"refusing to overwrite existing file that was not generated by codegraph: {self.out} "
                "(pass --force to overwrite)"
            )
        json_path = self.out.with_suffix(".json")
        if json_path.exists() and not ReportWriter.is_generated_json(json_path):
            raise ValueError(
                f"refusing to overwrite existing file that was not generated by codegraph: {json_path} "
                "(pass --force to overwrite)"
            )

    def drop_old_output(self, files):
        for previous in (self.out, self.out.with_suffix(".json")):
            try:
                rel = previous.resolve().relative_to(self.root).as_posix()
            except ValueError:
                continue
            files.pop(rel, None)


def ask_for_path():
    # strip quotes, dragging a folder into the terminal often adds them
    try:
        path = input("Project directory: ").strip().strip("\"'")
    except EOFError:
        sys.exit("no path given")
    if not path:
        sys.exit("no path given")
    return path


def snapshot_tree(root, ignored):
    state = {}
    for folder, dirs, filenames in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for filename in filenames:
            path = Path(folder, filename)
            if path in ignored:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            state[str(path)] = (stat.st_mtime_ns, stat.st_size)
    return state


def serve(app, host="127.0.0.1", port=8000, open_browser=False):
    """Serve the report and rebuild + auto-reload when files change."""
    app.quiet = False
    app.run()

    condition = threading.Condition()
    state = {"reload": 0, "busy": False, "stop": False}
    ignored = {app.out.resolve(), app.out.with_suffix(".json").resolve()}
    root = app.root

    def watcher():
        last = snapshot_tree(root, ignored)
        while not state["stop"]:
            time.sleep(1.0)
            current = snapshot_tree(root, ignored)
            if current == last:
                continue
            last = current
            if state["busy"]:
                continue
            state["busy"] = True
            try:
                print("\nchange detected, rebuilding...")
                app.run()
            except Exception as exc:  # keep the server alive on transient errors
                print(f"rebuild failed: {exc}")
            finally:
                state["busy"] = False
            with condition:
                state["reload"] += 1
                condition.notify_all()

    live_script = (
        "<script>try{const es=new EventSource('/events');"
        "es.onmessage=e=>{if(e.data==='reload')location.reload();};}catch(e){}</script>"
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if self.path in ("/", "/index.html", "/codegraph.html"):
                try:
                    html = app.out.read_text(encoding="utf-8")
                except OSError:
                    self.send_error(503, "report not built yet")
                    return
                html = html.replace("</body>", live_script + "</body>")
                body = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/codegraph.json":
                try:
                    body = app.out.with_suffix(".json").read_bytes()
                except OSError:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                with condition:
                    seen = state["reload"]
                try:
                    while not state["stop"]:
                        with condition:
                            condition.wait_for(
                                lambda: state["reload"] != seen or state["stop"], timeout=15
                            )
                            changed = state["reload"] != seen
                            seen = state["reload"]
                        if changed:
                            self.wfile.write(b"data: reload\n\n")
                        else:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            else:
                self.send_error(404)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=watcher, daemon=True)
    thread.start()
    url = f"http://{host}:{server.server_address[1]}/"
    print(f"serving {app.out} at {url}")
    print("watching for changes... press Ctrl+C to stop")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        state["stop"] = True
        with condition:
            condition.notify_all()
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description="Layered interactive code graph of a project")
    parser.add_argument("repo", nargs="?", help="project directory, asked for if left out")
    parser.add_argument("-o", "--out", help="output html file (default: <repo>/codegraph_out/codegraph.html)")
    parser.add_argument("--no-code", action="store_true",
                        help="do not embed source code in the HTML/JSON output")
    parser.add_argument("--force", action="store_true",
                        help="overwrite existing output files that were not generated by codegraph")
    parser.add_argument("--serve", action="store_true",
                        help="serve the report locally and rebuild on file changes")
    parser.add_argument("--port", type=int, default=8000, help="port for --serve (default: 8000)")
    parser.add_argument("--host", default="127.0.0.1", help="host for --serve (default: 127.0.0.1)")
    parser.add_argument("--open", action="store_true", help="open the report in a browser when done")
    parser.add_argument("-q", "--quiet", action="store_true", help="suppress build summary")
    parser.add_argument("--version", action="version", version=f"codegraph {VERSION}")
    args = parser.parse_args()

    root = Path(args.repo or ask_for_path()).expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"not a directory: {root}")
    try:
        app = CodeGraphApp(
            root,
            Path(args.out).expanduser().resolve() if args.out else None,
            include_code=not args.no_code,
            force=args.force,
            quiet=args.quiet,
        )
        if args.serve:
            serve(app, host=args.host, port=args.port, open_browser=args.open)
        else:
            app.run()
            if args.open:
                webbrowser.open(app.out.as_uri())
    except (ValueError, OSError) as exc:
        sys.exit(f"error: {exc}")
