"""Loading of a YAML file (or already-parsed data) into a Pydantic model, with errors located by
dotted field path."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from indijobhunter.config.errors import ConfigError, ConfigIssue

_FILE_FIELD = "<file>"
_ROOT_FIELD = "<root>"
_VALUE_ERROR_PREFIX = "Value error, "


def _fail(path: Path, field: str, message: str) -> ConfigError:
    return ConfigError(path, [ConfigIssue(field=field, message=message)])


def _join(root: str, loc: tuple[str | int, ...]) -> str:
    parts = ([root] if root else []) + [str(p) for p in loc]
    return ".".join(parts) or _ROOT_FIELD


def read_yaml_mapping(path: Path) -> dict[str, object]:
    """Read `path` as a YAML mapping (an empty file is an empty one), raising ConfigError on any
    problem."""
    data = _read_yaml(path)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise _fail(path, _ROOT_FIELD, "expected a mapping of settings")
    return data


def _read_yaml(path: Path) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise _fail(path, _FILE_FIELD, f"file not found: {path}") from None
    except OSError as exc:
        raise _fail(path, _FILE_FIELD, f"cannot read {path}: {exc.strerror or exc}") from exc

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        problem = getattr(exc, "problem", None) or "invalid YAML"
        where = f"line {mark.line + 1}: " if mark is not None else ""
        raise _fail(path, _FILE_FIELD, f"invalid YAML at {where}{problem}") from exc
    return data


def load_yaml_model[T: BaseModel](path: Path, model: type[T], *, root: str = "") -> T:
    """Read `path` as YAML and validate it into `model`, raising ConfigError on any problem."""
    data = _read_yaml(path)
    if data is None:
        raise _fail(path, _FILE_FIELD, f"file is empty: {path}")
    return validate_config_data(path, model, data, root=root)


def validate_config_data[T: BaseModel](
    source: Path, model: type[T], data: object, *, root: str = ""
) -> T:
    """Validate already-parsed data into `model`; every problem is a `ConfigIssue` of `source`.

    The YAML loader and the API (which receives JSON) report errors the same way.
    """
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        issues = [
            ConfigIssue(
                field=_join(root, error["loc"]),
                message=error["msg"].removeprefix(_VALUE_ERROR_PREFIX),
            )
            for error in exc.errors(include_url=False)
        ]
        raise ConfigError(source, issues) from exc
