# codegraph

Draws a layered, clickable graph of a project. Needs Python 3.10+.

    pip install -r requirements.txt
    python main.py

Output lands in `<project>/codegraph_out/`. It contains your source code.

## Layout

| File | Class | Job |
|---|---|---|
| codegraph/app.py | CodeGraphApp | runs the steps in order |
| codegraph/scanner.py | RepoScanner | finds and reads files |
| codegraph/layers.py | LayerClassifier | frontend, backend, api ... |
| codegraph/parsers/ | BaseParser and children, ParserFactory | functions, classes, imports |
| codegraph/resolver.py | ImportResolver | import string to file |
| codegraph/linkers.py | EdgeLinker and children | imports, calls, http, deploys |
| codegraph/graph.py | GraphBuilder | nodes and edges |
| codegraph/writer.py | ReportWriter | HTML, JSON, summary |
| codegraph/models.py | Symbol, SourceFile | data passed around |

To add a language, subclass `BaseParser` and return it from `ParserFactory.get`.
To add a link type, subclass `EdgeLinker`, list it in `GraphBuilder.add_edges`,
and add its colour to `edgeColor` in viewer.html.
