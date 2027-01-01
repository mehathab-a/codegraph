"""The two things everything else passes around."""
from dataclasses import dataclass, field


@dataclass
class Symbol:
    """A function, class or config block."""
    name: str
    kind: str
    start: int
    end: int
    doc: str = ""
    parent: str = None
    calls: list = field(default_factory=list)
    routes: list = field(default_factory=list)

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

    @property
    def text(self):
        return "\n".join(self.lines)
