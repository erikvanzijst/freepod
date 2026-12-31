from typing import Any


def value_for_path(data: dict[str, Any] | None, path: tuple[str, ...]) -> Any:
    """Read a value from a nested dict/list structure at the given path.

    Path segments are dict keys, except ``"*"`` which descends into the
    first element of a list.
    """
    current: Any = data or {}
    for key in path:
        if key == "*":
            if isinstance(current, list) and current:
                current = current[0]
                continue
            return None
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def set_value_at_path(
    data: dict[str, Any] | None, path: tuple[str, ...], value: Any
) -> None:
    """Write *value* into a nested dict/list structure at the given path."""
    if not data or not path:
        return
    current: Any = data
    for key in path[:-1]:
        if key == "*":
            if isinstance(current, list) and current:
                current = current[0]
                continue
            return
        if not isinstance(current, dict) or key not in current:
            return
        current = current[key]
    last = path[-1]
    if last == "*":
        if isinstance(current, list) and current:
            current[0] = value
    elif isinstance(current, dict):
        current[last] = value
