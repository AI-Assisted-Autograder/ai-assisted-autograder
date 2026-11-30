"""Safely extract registered target identifiers from a Python test suite.

The project reporting API uses ``ai_not_needed(target)`` and
``add_test_result(target, status, functional_test_feedback)``. This module
parses Python syntax with ``ast``; it never imports or executes the uploaded
script.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re

DEFAULT_CALL_NAMES = frozenset({"ai_not_needed", "add_test_result"})


@dataclass(frozen=True)
class ExtractedTarget:
    identifier: str
    line: int
    call_name: str
    inferred_kind: str


@dataclass(frozen=True)
class ExtractionResult:
    targets: tuple[ExtractedTarget, ...]
    unresolved: tuple[int, ...]
    errors: tuple[str, ...]

    def as_dict(self) -> dict:
        return {
            "targets": [asdict(target) for target in self.targets],
            "unresolved": list(self.unresolved),
            "errors": list(self.errors),
        }


def infer_target_kind(identifier: str) -> str:
    """Infer a target kind from its identifier spelling, conservatively."""
    value = identifier.strip().replace("\\", "/")
    leaf = value.rsplit("/", 1)[-1]

    # File-like identifiers include a path or a recognized filename extension.
    if "/" in value or re.search(r"\.(py|java|js|ts|tsx|jsx|c|h|cpp|cs|rb|go|rs)$", leaf, re.IGNORECASE):
        return "FILE"

    # Common path:member identifiers.
    member = value.rsplit(":", 1)[-1]
    if re.fullmatch(r"[A-Z][A-Za-z0-9]*", member) and any(ch.islower() for ch in member[1:]):
        return "CLASS"

    # Bare CamelCase class names, including acronym-style names.
    if re.fullmatch(r"[A-Z][A-Za-z0-9]*", value) and (value.isupper() or any(ch.islower() for ch in value[1:])):
        return "CLASS"

    return "METHOD"


def _call_name(function: ast.expr) -> str | None:
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def _target_argument(call: ast.Call) -> ast.expr | None:
    """Return the target argument, positional first or ``target=...``."""
    if call.args:
        return call.args[0]
    for keyword in call.keywords:
        if keyword.arg == "target":
            return keyword.value
    return None


def _resolve_expression(expression: ast.expr | None, variables: dict[str, str]) -> str | None:
    """Resolve only string literals and known simple variable aliases."""
    if expression is None:
        return None
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return expression.value
    if isinstance(expression, ast.Name):
        return variables.get(expression.id)
    # Never evaluate concatenation, f-strings, calls, or computed expressions.
    return None


def _assigned_names(target: ast.expr) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for element in target.elts:
            names.update(_assigned_names(element))
        return names
    return set()


def _calls_in(node: ast.AST):
    """Yield calls in one statement, ordered by source location."""
    calls = [child for child in ast.walk(node) if isinstance(child, ast.Call)]
    return sorted(calls, key=lambda call: (call.lineno, call.col_offset))


def _merge_branches(before: dict[str, str], branches: list[dict[str, str]]) -> dict[str, str]:
    """Keep values identical across all possible branches."""
    if not branches:
        return before

    merged: dict[str, str] = {}
    all_names = set(before)
    for branch in branches:
        all_names.update(branch)

    for name in all_names:
        values = [branch.get(name) for branch in branches]
        if values and values[0] is not None and all(value == values[0] for value in values):
            merged[name] = values[0]

    return merged


def _extract_call(call: ast.Call, variables: dict[str, str], names: set[str], extracted: list[ExtractedTarget], unresolved: list[int]) -> None:
    call_name = _call_name(call.func)
    if call_name not in names:
        return

    identifier = _resolve_expression(_target_argument(call), variables)
    if not isinstance(identifier, str) or not identifier.strip():
        unresolved.append(call.lineno)
        return

    identifier = identifier.strip()
    extracted.append(ExtractedTarget(identifier, call.lineno, call_name, infer_target_kind(identifier)))


def _process_block(statements: list[ast.stmt], variables: dict[str, str], names: set[str], extracted: list[ExtractedTarget], unresolved: list[int]) -> dict[str, str]:
    """Process statements in order with conservative scope and branch handling."""
    current = dict(variables)

    for statement in statements:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Functions can reference module-level constants.
            function_variables = dict(current)
            for expression in [*statement.decorator_list, *statement.args.defaults, *statement.args.kw_defaults]:
                if expression is not None:
                    for call in _calls_in(expression):
                        _extract_call(call, current, names, extracted, unresolved)
            _process_block(statement.body, function_variables, names, extracted, unresolved)
            continue

        if isinstance(statement, ast.ClassDef):
            for expression in [*statement.decorator_list, *statement.bases, *statement.keywords]:
                if isinstance(expression, ast.AST):
                    for call in _calls_in(expression):
                        _extract_call(call, current, names, extracted, unresolved)
            _process_block(statement.body, dict(current), names, extracted, unresolved)
            continue

        if isinstance(statement, ast.If):
            for call in _calls_in(statement.test):
                _extract_call(call, current, names, extracted, unresolved)
            body_values = _process_block(statement.body, current, names, extracted, unresolved)
            else_values = _process_block(statement.orelse, current, names, extracted, unresolved)
            current = _merge_branches(current, [body_values, else_values])
            continue

        if isinstance(statement, (ast.For, ast.AsyncFor, ast.While)):
            expression = statement.iter if isinstance(statement, (ast.For, ast.AsyncFor)) else statement.test
            for call in _calls_in(expression):
                _extract_call(call, current, names, extracted, unresolved)
            body_values = _process_block(statement.body, current, names, extracted, unresolved)
            else_values = _process_block(statement.orelse, current, names, extracted, unresolved)
            # Loops may execute zero times.
            current = _merge_branches(current, [current, body_values, else_values])
            continue

        # Handle unsupported compound constructs conservatively.
        if isinstance(statement, (ast.Try, ast.With, ast.AsyncWith, ast.Match)):
            for call in _calls_in(statement):
                if _call_name(call.func) in names:
                    unresolved.append(call.lineno)
            for child in ast.walk(statement):
                if isinstance(child, ast.Assign):
                    for target in child.targets:
                        for name in _assigned_names(target):
                            current.pop(name, None)
                elif isinstance(child, (ast.AnnAssign, ast.AugAssign)):
                    for name in _assigned_names(child.target):
                        current.pop(name, None)
            continue

        # Extract calls before applying assignments.
        for call in _calls_in(statement):
            _extract_call(call, current, names, extracted, unresolved)

        if isinstance(statement, ast.Assign):
            value = _resolve_expression(statement.value, current)
            for target in statement.targets:
                for name in _assigned_names(target):
                    if value is None:
                        current.pop(name, None)
                    else:
                        current[name] = value

        elif isinstance(statement, ast.AnnAssign):
            value = _resolve_expression(statement.value, current) if statement.value is not None else None
            for name in _assigned_names(statement.target):
                if value is None:
                    current.pop(name, None)
                else:
                    current[name] = value

        elif isinstance(statement, ast.AugAssign):
            for name in _assigned_names(statement.target):
                current.pop(name, None)

    return current


def extract_targets(source: str, call_names=None) -> ExtractionResult:
    """Extract distinct target IDs from known reporting API calls.

    String constants and simple aliases are resolved statically. Function bodies
    inherit known module-level string constants. Uploaded code is never executed.
    """
    if not isinstance(source, str):
        return ExtractionResult((), (), ("Python source must be text.",))

    names = set(DEFAULT_CALL_NAMES if call_names is None else call_names)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        line = exc.lineno or "?"
        return ExtractionResult((), (), (f"Syntax error on line {line}: {exc.msg}",))

    extracted: list[ExtractedTarget] = []
    unresolved: list[int] = []
    _process_block(tree.body, {}, names, extracted, unresolved)

    # Keep the first occurrence of each distinct identifier.
    extracted.sort(key=lambda target: target.line)
    unique: list[ExtractedTarget] = []
    seen: set[str] = set()

    for target in extracted:
        if target.identifier not in seen:
            seen.add(target.identifier)
            unique.append(target)

    return ExtractionResult(tuple(unique), tuple(sorted(set(unresolved))), ())


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract target IDs from a Python autograder script without running it.")
    parser.add_argument("script", help="Path to the original Python functional test/autograder script")
    args = parser.parse_args()
    result = extract_targets(Path(args.script).read_text(encoding="utf-8"))
    print(json.dumps(result.as_dict(), indent=2))


if __name__ == "__main__":
    main()
