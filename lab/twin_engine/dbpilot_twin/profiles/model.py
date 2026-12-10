from dataclasses import dataclass
from typing import Any

from ..safety import Target


def identifier(name):
    return "[" + name.replace("]", "]]") + "]"


@dataclass(frozen=True)
class Workload:
    name: str
    kind: str
    sql: str
    definitions: str
    parameters: dict[str, Any]
    expected: tuple | int
    clients: int = 1
    identity_insert: tuple[str, str] | None = None


@dataclass(frozen=True)
class Index:
    schema: str
    table: str
    name: str
    keys: tuple[str, ...]
    include: tuple[str, ...] = ()

    @property
    def qualified_table(self):
        return f"{identifier(self.schema)}.{identifier(self.table)}"

    @property
    def sql(self):
        key_list = ", ".join(map(identifier, self.keys))
        include = f" INCLUDE ({', '.join(map(identifier, self.include))})" if self.include else ""
        return f"CREATE INDEX {identifier(self.name)} ON {self.qualified_table} ({key_list}){include};"


@dataclass(frozen=True)
class Profile:
    name: str
    source: Target
    twins: tuple[Target, Target]
    index: Index
    workloads: tuple[Workload, ...]
