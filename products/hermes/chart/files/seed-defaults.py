"""Write Freepod's defaults into the tenant's own config.yaml.

Run by the `managed` init container, as root, before Hermes starts:

    python -I seed-defaults.py <config.yaml> <example> <defaults.json>

Each default is a dotted key and a value. It is written only where the
tenant's config.yaml doesn't set that key, so whatever the tenant sets,
including the upstream default, stays theirs. A missing config.yaml is first
seeded from upstream's example, as the image's own entrypoint would.

The tenant and the agent own /opt/data, so the file is not trusted: a link or
anything other than a regular file is left alone, and the result replaces the
file rather than writing through it. Nothing here may stop Hermes from
starting; every problem is logged and skipped.
"""

import json
import os
import stat
import sys
import tempfile

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap


def log(message):
    print(f"[seed-defaults] {message}", flush=True)


def read_regular(path):
    """The file's text, or None if it is missing; refuses links and non-files."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, encoding="utf-8") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("not a regular file")
        return handle.read()


def apply_defaults(data, defaults):
    """Set each dotted key the mapping doesn't have; returns the keys set."""
    applied = []
    for dotted, value in defaults.items():
        *parents, leaf = dotted.split(".")
        node = data
        for part in parents:
            child = node.get(part)
            if child is None:
                child = node[part] = CommentedMap()
            if not isinstance(child, dict):
                break
            node = child
        else:
            if leaf not in node:
                node[leaf] = value
                applied.append(dotted)
    return applied


def seed(config_path, example_path, defaults_path):
    with open(defaults_path, encoding="utf-8") as handle:
        defaults = json.load(handle)
    if not defaults:
        return

    text = read_regular(config_path)
    if text is None:
        try:
            text = read_regular(example_path) or ""
        except OSError as error:
            log(f"no example config ({error}); starting from an empty one")
            text = ""

    yaml = YAML()
    yaml.preserve_quotes = True
    data = yaml.load(text) if text.strip() else None
    if data is None:
        data = CommentedMap()
    if not isinstance(data, dict):
        log(f"{config_path} is not a mapping; left alone")
        return

    applied = apply_defaults(data, defaults)
    if not applied and os.path.lexists(config_path):
        return

    directory = os.path.dirname(config_path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".config.yaml.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            yaml.dump(data, handle)
        os.chmod(tmp, 0o640)
        os.replace(tmp, config_path)
    except BaseException:
        os.unlink(tmp)
        raise
    log(f"set {', '.join(applied) or 'nothing'} in {config_path}")


def main():
    config_path, example_path, defaults_path = sys.argv[1:4]
    try:
        seed(config_path, example_path, defaults_path)
    except Exception as error:  # never block startup
        log(f"skipped: {error}")


if __name__ == "__main__":
    main()
