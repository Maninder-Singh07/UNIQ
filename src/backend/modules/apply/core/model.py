"""A tiny stdlib model layer.

Provides the subset of pydantic used by the schemas — defaults (including
default factories), ``model_dump`` (JSON-safe), and reconstruction from raw
dicts (``parse``) — with no third-party dependency. If pydantic is installed it
may be swapped in later; call-sites only use these primitives.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import typing
from dataclasses import field as dc_field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Optional, Union, get_args, get_origin


def _is_optional(tp: Any) -> bool:
    return get_origin(tp) is Union and type(None) in get_args(tp)


def _coerce(tp: Any, value: Any) -> Any:
    """Best-effort coercion from raw JSON data into the declared type."""
    if value is None:
        return None
    origin = get_origin(tp)
    if origin in (list, tuple):
        inner = get_args(tp)[0] if get_args(tp) else Any
        return [_coerce(inner, v) for v in value]
    if origin is dict:
        args = get_args(tp) or (str, Any)
        value_tp = args[1] if len(args) > 1 else Any
        return {k: _coerce(value_tp, v) for k, v in value.items()}
    if _is_optional(tp):
        inner = next(a for a in get_args(tp) if a is not type(None))
        return _coerce(inner, value)
    if isinstance(tp, type):
        if issubclass(tp, Model):
            return value if isinstance(value, tp) else tp.parse(value)
        if issubclass(tp, Enum):
            return value if isinstance(value, tp) else tp(value)
        if tp is datetime:
            return value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return value


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, Model):
        return {f.name: _to_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_jsonable(v) for k, v in value.items()}
    return value


class Model:
    """Base class: subclass as a dataclass and get validation-free DTOs."""

    def __init_subclass__(cls, **kwargs: Any) -> None:  # noqa: D105
        super().__init_subclass__(**kwargs)
        dataclasses.dataclass(cls)  # apply dataclass semantics to the subclass

    # -- serialisation -----------------------------------------------------
    def model_dump(self, mode: str = "json") -> dict[str, Any]:
        return _to_jsonable(self)

    def dict(self) -> dict[str, Any]:  # pydantic-1 style alias
        return self.model_dump()

    def json(self) -> str:
        return json.dumps(self.model_dump(), default=str)

    # -- parsing -------------------------------------------------------------
    @classmethod
    def _resolved_hints(cls) -> dict[str, Any]:
        # typing.get_type_hints can fail on 3.10 with PEP-563 when a field has
        # a leading default before it; fall back to evaluating each annotation
        # string in the defining module's namespace.
        module = sys.modules[cls.__module__]
        globalns = vars(module)
        try:
            return typing.get_type_hints(cls, globalns)
        except Exception:
            hints: dict[str, Any] = {}
            for name, raw in getattr(cls, "__annotations__", {}).items():
                if isinstance(raw, str):
                    try:
                        hints[name] = eval(raw, globalns)  # noqa: S307 - trusted local annotations
                    except Exception:
                        hints[name] = Any
                else:
                    hints[name] = raw
            return hints

    @classmethod
    def parse(cls: type["M"], data: dict[str, Any]) -> "M":
        hints = cls._resolved_hints()
        kwargs: dict[str, Any] = {}
        for f in dataclasses.fields(cls):
            if f.name in data:
                kwargs[f.name] = _coerce(hints.get(f.name, f.type), data[f.name])
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def model_validate(cls: type["M"], data: dict[str, Any]) -> "M":  # pydantic-2 alias
        return cls.parse(data)


M = Any  # forward type alias used in the helpers above


def field(default_factory: Optional[Callable[[], Any]] = None, default: Any = dataclasses.MISSING):
    """Convenience mirroring pydantic's ``Field(default_factory=...)``."""
    if default_factory is not None:
        return dc_field(default_factory=default_factory)
    if default is not dataclasses.MISSING:
        return dc_field(default=default)
    return dc_field()
