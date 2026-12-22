"""Custom SQLAlchemy column types.

The pgvector extension is queried with its native ``vector`` type without adding the
``pgvector`` Python package as a runtime dependency: values are rendered as pgvector
text literals (``[0.1,0.2,...]``) and parsed back into ``list[float]``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.types import UserDefinedType


class Vector(UserDefinedType[Any]):
    cache_ok = True

    def __init__(self, dim: int) -> None:
        super().__init__()
        self.dim = int(dim)

    def get_col_spec(self, **kw: Any) -> str:
        del kw
        return f"vector({self.dim})"

    def bind_processor(self, dialect: Any) -> Any:
        del dialect

        def process(value: Any) -> str | None:
            if value is None:
                return None
            if isinstance(value, str):
                return value
            return "[" + ",".join(repr(float(item)) for item in value) + "]"

        return process

    def result_processor(self, dialect: Any, coltype: Any) -> Any:
        del dialect, coltype

        def process(value: Any) -> list[float] | None:
            if value is None:
                return None
            if isinstance(value, str):
                inner = value.strip().strip("[]")
                if not inner:
                    return []
                return [float(part) for part in inner.split(",") if part.strip()]
            return [float(item) for item in value]

        return process


__all__ = ["Vector"]
