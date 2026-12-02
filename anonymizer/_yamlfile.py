"""One YAML file read as a node tree, so that every error names its file and line.

Shared by the people directory (step 2) and the shift list (step 3): an invalid file stops
start-up, because a silently skipped entry would leak names (design, "Validation").
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml


class DataFileError(ValueError):
    """An input file is invalid. The message starts with ``<path>:<line>:``."""

    def __init__(self, path: os.PathLike | str, line: int, message: str):
        self.path, self.line, self.message = Path(path), line, message
        super().__init__(f"{self.path}:{line}: {message}")


class YamlFile:
    """One YAML file. ``error_cls`` is the ``DataFileError`` subclass raised for this file."""

    def __init__(self, path: os.PathLike | str, error_cls: type[DataFileError] = DataFileError):
        self.path = Path(path)
        self.error_cls = error_cls
        self._loader = yaml.SafeLoader(self.path.read_text(encoding="utf-8"))
        try:
            self.root = self._loader.get_single_node()
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None) or getattr(e, "context_mark", None)
            raise error_cls(self.path, mark.line + 1 if mark else 1, f"invalid YAML: {e}") from None

    def error(self, node, message: str) -> DataFileError:
        return self.error_cls(self.path, node.start_mark.line + 1 if node is not None else 1, message)

    def value(self, node):
        return self._loader.construct_object(node, deep=True)
