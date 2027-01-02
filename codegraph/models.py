"""The two things everything else passes around."""
from dataclasses import dataclass, field


@dataclass
class Symbol:
    """A function, class, interface, config block or similar."""
    name: str
    kind: str
    start: int
    end: int
    doc: str = ""
    parent: str = None
    calls: list = field(default_factory=list)
    routes: list = field(default_factory=list)

    @property
    def short_name(self):
        return self.name.rsplit(".", 1)[-1]


@dataclass
class SourceFile:
    path: str
    ext: str
    lines: list
    layer: str = "other"
    doc: str = ""
    parser: str = "file-level only"
    symbols: list = field(default_factory=list)
    imports: list = field(default_factory=list)  # (module, name, alias)
    routes: list = field(default_factory=list)   # routes not owned by a symbol
    default_export: str = ""

    @property
    def text(self):
        return "\n".join(self.lines)
