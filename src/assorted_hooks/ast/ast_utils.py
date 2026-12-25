r"""AST based utilities for the assorted_hooks package."""

__all__ = [
    # Types
    "Func",
    "FunctionKind",
    # Classes
    "AttributeVisitor",
    "OverloadCTX",
    "FunctionCTX",
    "OverloadVisitor",
    # Functions
    "get_full_name",
    "get_full_name_and_parent",
    "get_imported_symbols",
    "has_typing_decorator",
    "has_union",
    "patch_node",
    # checks
    "is_abc",
    "is_abstractmethod",
    "is_concrete_class",
    "is_decorated_with",
    "is_dunder_all",
    "is_dunder_main",
    "is_function_def",
    "is_future_import",
    "is_literal_list",
    "is_overload",
    "is_protocol",
    "is_pure_attribute",
    "is_staticmethod",
    "is_typeddict",
    "is_typing_union",
    "is_union",
    # Iterators
    "yield_aliases",
    "yield_classes",
    "yield_concrete_classes",
    "yield_dunder_all",
    "yield_methods",
    "yield_non_method_functions",
    "yield_functions",
    "yield_overloads_and_context",
    "yield_functions_and_context",
    "yield_imported_attributes",
    "yield_namespace_and_funcs",
    "yield_overloads",
    "yield_pure_attributes",
]

import ast
import logging
import warnings
from ast import (
    AST,
    AnnAssign,
    Assign,
    AsyncFunctionDef,
    Attribute,
    AugAssign,
    BinOp,
    BitOr,
    Call,
    ClassDef,
    Compare,
    Constant,
    Eq,
    FunctionDef,
    If,
    Import,
    ImportFrom,
    List,
    MatchValue,
    Module,
    Name,
    Subscript,
)
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import KW_ONLY, dataclass, field
from enum import StrEnum
from typing import NamedTuple, Self, TypeGuard, override

__logger__ = logging.getLogger(__name__)

type Func = FunctionDef | AsyncFunctionDef
r"""Type alias for function-defs."""


def get_full_name(node: AST, /) -> str:
    r"""Get the full name of an attribute.

    Example:
        Given node `c` in `a.b.c`, then returns `"a.b.c"`.
    """
    match node:
        case Call(func=Attribute() | Name() as func):
            return get_full_name(func)
        case Attribute(value=Attribute() | Name() as value, attr=attr):
            string = get_full_name(value)
            return f"{string}.{attr}"
        case Name(id=node_id):
            return node_id
        case _:
            raise TypeError(f"Expected Call, Attribute or Name, got {type(node)=!r}")


def get_full_name_and_parent(node: Attribute | Name, /) -> tuple[Name, str]:
    r"""Get the full name as well as parent node.

    Example:
        Given node is `c` in `a.b.c`, then returns `(a, "a.b.c")`
    """
    match node:
        case Attribute(value=Attribute() | Name() as value, attr=attr):
            parent, string = get_full_name_and_parent(value)
            return parent, f"{string}.{attr}"
        case Name(id=node_id):
            return node, node_id
        case _:
            raise TypeError(f"Expected Attribute or Name, got {type(node)=!r}")


def get_imported_symbols(tree: AST, /) -> dict[str, str]:
    r"""Get all imported symbols as a dictionary alias -> fullname.

    For example, `import pandas as pd` would yield `{"pd": "pandas"}`.
    """
    imported_symbols = {}

    # Skip expressions, patterns, and function signatures. Traverse other nodes,
    # including unfamiliar containers, in breadth-first order so repeated aliases
    # resolve as before.
    queue = deque([tree])
    while queue:
        match node := queue.popleft():
            case Import(names=names):
                for alias in names:
                    imported_symbols[alias.asname or alias.name] = alias.name

            case ImportFrom(module=module, names=names) if module is not None:
                for alias in names:
                    full_name = f"{module}.{alias.name}"
                    imported_symbols[alias.asname or alias.name] = full_name

            case ast.expr() | ast.pattern() | ast.arguments() | ast.type_param():
                # These subtrees cannot contain import statements.
                pass
            case _:
                # Traverse unfamiliar containers too, preserving ast.walk order.
                queue.extend(ast.iter_child_nodes(node))

    return imported_symbols


def has_union(tree: AST, /, *, allow_optional: bool) -> bool:
    r"""True if the return node is a union."""
    return any(is_union(node, allow_optional=allow_optional) for node in ast.walk(tree))


def is_decorated_with(node: Func, name: str, /) -> bool:
    r"""Checks if the function is decorated with a certain decorator."""
    return name in (get_full_name(d) for d in node.decorator_list)


def is_dunder_main(node: AST, /) -> TypeGuard[If]:
    r"""Check whether node is `if __name__ == "__main__":` check."""
    match node:
        case If(
            test=Compare(
                left=Name(id="__name__"),
                ops=[Eq()],
                comparators=[Constant(value="__main__")],
            )
        ):
            return True
        case _:
            return False


def is_dunder_all(node: AST, /) -> TypeGuard[Assign | AnnAssign | AugAssign]:
    r"""Check whether a node is __all__."""
    match node:
        case Assign(targets=[Name(id="__all__")]):
            return True
        case Assign(targets=targets) if "__all__" in (
            getattr(t, "id", None) for t in targets
        ):
            raise ValueError("Multiple targets in __all__ assignment.")
        case AnnAssign(target=Name(id="__all__")):
            return True
        case _:
            return False


def is_future_import(node: AST, /) -> TypeGuard[Import | ImportFrom]:
    r"""Check whether a node is a future import."""
    match node:
        case ImportFrom(module=module):
            return module == "__future__"
        case Import(names=names):
            return any(imp.name == "__future__" for imp in names)
        case _:
            return False


def is_literal_list(node: object, /) -> TypeGuard[List]:
    r"""Check whether node is a literal list of strings."""
    match node:
        case List(elts=elts):
            return all(
                isinstance(e, Constant) and isinstance(e.value, str) for e in elts
            )
        case _:
            return False


def is_function_def(node: AST, /) -> TypeGuard[Func]:
    r"""True if the return node is a function definition."""
    return isinstance(node, FunctionDef | AsyncFunctionDef)


def has_typing_decorator(
    func: Func, name: str, imported_symbols: Mapping[str, str], /
) -> bool:
    r"""Check for a decorator from typing or typing_extensions, resolving import aliases."""
    qualified_names = (f"typing.{name}", f"typing_extensions.{name}")
    for decorator in func.decorator_list:
        match decorator:
            case Name(id=alias):
                qualified_name = imported_symbols.get(alias)
            case Attribute(value=Name(id=module), attr=attr) if attr == name:
                qualified_name = f"{imported_symbols.get(module, module)}.{attr}"
            case _:
                continue
        if qualified_name in qualified_names:
            return True
    return False


def is_overload(
    node: AST, /, *, imported_symbols: Mapping[str, str] | None = None
) -> bool:
    r"""Check for a bare overload decorator or resolve it using the provided imports."""
    return is_function_def(node) and (
        any(
            isinstance(deco, Name) and deco.id == "overload"
            for deco in node.decorator_list
        )
        or (
            imported_symbols is not None
            and has_typing_decorator(node, "overload", imported_symbols)
        )
    )


def is_staticmethod(node: Func, /) -> bool:
    r"""Check whether a function has a staticmethod decorator."""
    return any(
        isinstance(deco, Name) and deco.id == "staticmethod"
        for deco in node.decorator_list
    )


def is_abstractmethod(node: AST, /) -> TypeGuard[FunctionDef]:
    r"""Check whether a node is an abstract method."""
    return isinstance(node, FunctionDef) and any(
        isinstance(deco, Name) and deco.id == "abstractmethod"
        for deco in node.decorator_list
    )


def is_typing_union(node: AST, /) -> TypeGuard[Subscript]:
    r"""True if the return node is a union."""
    match node:
        case Subscript(value=Name(id="Union")):
            return True
        case _:
            return False


def is_union(
    node: AST, /, *, allow_optional: bool = True
) -> TypeGuard[Subscript | BinOp]:
    r"""True if the return node is a union."""
    match node:
        case Subscript(value=Name(id="Union"), slice=ast.Tuple(elts=elts)):
            return not (
                allow_optional
                and len(elts) == 2
                and any(isinstance(e, Constant) and e.value is None for e in elts)
            )

        case BinOp(op=BitOr(), left=left, right=right):
            return not (
                allow_optional
                and (
                    (isinstance(left, Constant) and left.value is None)
                    or (isinstance(right, Constant) and right.value is None)
                )
            )

        case _:
            return False


def is_pure_attribute(node: AST, /) -> TypeGuard[Attribute]:
    r"""Check whether a node is a pure attribute."""
    match node:
        case Attribute(value=value):
            return isinstance(value, Name) or is_pure_attribute(value)
        case _:
            return False


def is_concrete_class(node: AST, /) -> TypeGuard[ClassDef]:
    match node:
        case ClassDef(bases=bases, keywords=keywords, body=body):
            return not (
                any(map(is_protocol, bases))
                or any(map(is_typeddict, bases))
                or any(map(is_abc, bases))
                or any(keyword.arg == "metaclass" for keyword in keywords)
                or any(map(is_abstractmethod, body))
            )
        case _:
            return False


def yield_pure_attributes(tree: AST, /) -> Iterator[Attribute]:
    r"""Get all nodes that consist only of attributes."""
    yield from AttributeVisitor(tree)


def yield_overloads(tree: AST, /) -> Iterator[Func]:
    r"""Get all function definitions that are decorated with `@overload`."""
    for node in ast.walk(tree):
        match node:
            case FunctionDef(decorator_list=[Name(id="overload"), *_]):
                yield node
            case AsyncFunctionDef(decorator_list=[Name(id="overload"), *_]):
                yield node
            case _:
                continue


def yield_functions(tree: AST, /) -> Iterator[Func]:
    r"""Get all function-defs from the tree."""
    for node in ast.walk(tree):
        if isinstance(node, FunctionDef | AsyncFunctionDef):
            yield node


def yield_classes(tree: AST, /) -> Iterator[ClassDef]:
    r"""Get all class-definitions from the tree."""
    for node in ast.walk(tree):
        if isinstance(node, ClassDef):
            yield node


def yield_methods(tree: AST, /) -> Iterator[Func]:
    r"""Get all functions that are defined directly inside class bodies."""
    for cls in yield_classes(tree):
        for node in cls.body:
            if isinstance(node, FunctionDef | AsyncFunctionDef):
                yield node


def yield_non_method_functions(tree: AST, /) -> Iterator[Func]:
    r"""Get all functions that are nod defined inside class body."""
    class_context: set[AST] = set()

    for node in ast.walk(tree):
        match node:
            case ClassDef(body=body):
                class_context.update(body)
            # FIXME: https://github.com/python/cpython/issues/106246
            case FunctionDef() | AsyncFunctionDef():
                if node not in class_context:
                    yield node
            case _:
                continue


def yield_namespace_and_funcs(
    tree: AST, /, *, namespace: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], Func]]:
    r"""Yields both namespace and function node."""
    for node in ast.iter_child_nodes(tree):
        match node:
            case FunctionDef(name=name) as func:
                yield namespace, func
                yield from yield_namespace_and_funcs(func, namespace=(*namespace, name))
            case AsyncFunctionDef(name=name) as func:
                yield namespace, func
                yield from yield_namespace_and_funcs(func, namespace=(*namespace, name))
            case ClassDef(name=name) as cls:
                yield from yield_namespace_and_funcs(cls, namespace=(*namespace, name))
            case _:
                continue


def yield_dunder_all(tree: Module, /) -> Iterator[Assign | AnnAssign | AugAssign]:
    r"""Get the __all__ node from the tree."""
    # NOTE: we are only interested in the module body.
    for node in tree.body:
        if is_dunder_all(node):
            yield node


def yield_imported_attributes(tree: AST, /) -> Iterator[tuple[Attribute, Name, str]]:
    r"""Finds attributes that can be replaced by directly imported symbols."""
    imported_symbols = get_imported_symbols(tree)
    if not imported_symbols:
        return

    # Preserve source traversal order without recursive visitor/generator overhead.
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, MatchValue) and isinstance(node.value, Attribute):
            continue
        # These nodes cannot contain attribute expressions.
        if isinstance(node, (Name, Constant, Import, ImportFrom)):
            continue
        if not isinstance(node, Attribute):
            stack.extend(reversed(list(ast.iter_child_nodes(node))))
            continue

        # Like AttributeVisitor, only inspect the outermost attribute, including
        # skipping attributes whose value contains a call or subscript.
        if node.attr in imported_symbols and is_pure_attribute(node):
            parent, string = get_full_name_and_parent(node)

            _, tail = string.split(".", maxsplit=1)
            # Resolve module aliases (pd -> pandas) to also catch pd.DataFrame.
            parent_alias = imported_symbols.get(parent.id, parent.id)
            # e.g. DataFrame -> pandas.DataFrame; match either spelling.
            if imported_symbols[node.attr] in (string, f"{parent_alias}.{tail}"):
                yield node, parent, string


def yield_aliases(tree: AST, /) -> Iterator[ast.alias]:
    r"""Yield alias nodes from AST."""
    for node in ast.walk(tree):
        match node:
            case Attribute(attr=attr, value=Name(id=name), lineno=lineno):
                yield ast.alias(name=f"{name}.{attr}", lineno=lineno)
            case Import(names=names):
                yield from names
            case ImportFrom(module=module, names=names):
                yield from (
                    ast.alias(name=f"{module}.{alias.name}", lineno=alias.lineno)
                    for alias in names
                )
            case _:
                continue


def yield_concrete_classes(tree: AST, /) -> Iterator[ClassDef]:
    r"""Yield concrete classes."""
    for node in ast.walk(tree):
        if is_concrete_class(node):
            yield node


def is_protocol(node: AST, /) -> bool:
    r"""Check if the node is a protocol."""
    match node:
        case ClassDef(bases=bases):
            return any(map(is_protocol, bases))
        case Name(id="Protocol"):
            return True
        case Attribute(attr="Protocol"):
            return True
        case _:
            return False


def is_abc(node: AST, /) -> bool:
    match node:
        case ClassDef(bases=bases):
            return any(map(is_abc, bases))
        case Name(id="ABC" | "ABCMeta"):
            return True
        case Attribute(attr="ABC" | "ABCMeta"):
            return True
        case _:
            return False


def is_typeddict(node: AST, /) -> bool:
    match node:
        case ClassDef(bases=bases):
            return any(map(is_typeddict, bases))
        case Name(id="TypedDict"):
            return True
        case Attribute(attr="TypedDict"):
            return True
        case _:
            return False


@dataclass
class AttributeVisitor(ast.NodeVisitor):
    r"""Get all attributes from the tree.

    Excludes MatchValue(value=Attribute()) nodes.
    """

    tree: AST

    def __iter__(self) -> Iterator[Attribute]:
        r"""Iterate over the tree."""
        yield from self.generic_visit(self.tree)

    @override
    def generic_visit(self, node: AST) -> Iterator[Attribute]:
        r"""Generic visit method."""
        match node:
            case MatchValue(value=Attribute()):
                # skip
                pass
            case Attribute() as attr:
                if is_pure_attribute(attr):
                    yield attr
            case _:
                for child in ast.iter_child_nodes(node):
                    yield from self.visit(child)


class FunctionKind(StrEnum):
    r"""Function kind enum."""

    FUNCTION = "function"
    METHOD = "method"

    @staticmethod
    def from_context(node: AST | None, /) -> FunctionKind:
        r"""Get the function kind from the context."""
        match node:
            case ClassDef():
                return FunctionKind.METHOD
            case _:
                return FunctionKind.FUNCTION


def yield_functions_and_context(
    tree: AST, /, *, context: Func | ClassDef | None = None
) -> Iterator[FunctionCTX]:
    r"""Functional alternative to `FunctionContextVisitor`."""
    for node in (nodes := list(ast.iter_child_nodes(tree))):
        match node:
            case FunctionDef() | AsyncFunctionDef() as fn:
                yield FunctionCTX(fn, context=context)
                # recurse into function body
                yield from yield_functions_and_context(fn, context=fn)
            case ClassDef() as cls:
                # recurse into class body
                yield from yield_functions_and_context(cls, context=cls)
            case _:
                nodes.extend(ast.iter_child_nodes(node))


@dataclass(slots=True)
class FunctionCTX:
    r"""Function node with context."""

    node: Func
    context: Func | ClassDef | Module | None = None

    @property
    def kind(self) -> FunctionKind:
        r"""The function kind."""
        return FunctionKind.from_context(self.context)


def yield_overloads_and_context(
    tree: AST,
    /,
    *,
    context: Func | ClassDef | None = None,
    imported_symbols: Mapping[str, str] | None = None,
) -> Iterator[OverloadCTX]:
    r"""Group functions with their overloads, resolving decorators using the tree's imports."""
    if imported_symbols is None:
        imported_symbols = get_imported_symbols(tree)
    nodes = list(ast.iter_child_nodes(tree))
    fn_dict: dict[str, OverloadCTX] = {}

    for node in nodes:
        match node:
            case FunctionDef(name=name) | AsyncFunctionDef(name=name) as fn:
                if name not in fn_dict:
                    fn_dict[name] = OverloadCTX(name, context=context)
                if is_overload(fn, imported_symbols=imported_symbols):
                    fn_dict[name].overloads.append(fn)
                else:
                    # if implementation is found, pop immediately.
                    fn_dict[name].implementation = fn
                    yield fn_dict.pop(name)
                # recurse into function body
                yield from yield_overloads_and_context(
                    fn, context=fn, imported_symbols=imported_symbols
                )
            case ClassDef() as cls:
                # recurse into class body
                yield from yield_overloads_and_context(
                    cls, context=cls, imported_symbols=imported_symbols
                )
            case _:
                nodes.extend(ast.iter_child_nodes(node))

    # yield all discovered functions
    yield from fn_dict.values()


@dataclass(slots=True)
class OverloadCTX:
    r"""Context for overloaded functions."""

    name: str
    r"""Function name."""

    _: KW_ONLY

    context: Func | ClassDef | Module | None
    r"""Function context."""
    implementation: Func | None = None
    r"""Implementation of the function."""
    overloads: list[Func] = field(default_factory=list)
    r"""List of associated overloads."""

    @property
    def kind(self) -> FunctionKind:
        r"""The function kind."""
        return FunctionKind.from_context(self.context)


class OverloadVisitor(ast.NodeVisitor):
    r"""Get all function-defs and corresponding overloads from the tree.

    Each def is paired with a list of associated overloads.
    """

    tree: AST
    r"""Parent node of the current node."""
    context: Module | ClassDef | FunctionDef | AsyncFunctionDef | None
    r"""Context of the current node."""
    funcs: list[Func]
    r"""List of functions."""

    def __init__(self, tree: AST, /, context: Func | ClassDef | None = None) -> None:
        super().__init__()
        self.tree = tree
        self.context = context
        self.fn_dict: dict[str, OverloadCTX] = {}

    def __iter__(self) -> Iterator[OverloadCTX]:
        r"""Iterate over the tree."""
        return iter(self.generic_visit(self.tree))

    def _add_fn(self, func: Func) -> Iterator[OverloadCTX]:
        name = func.name
        # check if the function is already defined
        if name not in self.fn_dict:
            self.fn_dict[name] = OverloadCTX(name, context=self.context)
        if is_overload(func):
            self.fn_dict[name].overloads.append(func)
        else:
            # as soon as we find a non-overload, we clear the function from the dict
            # since subsequent overloads will be on a "new" function
            self.fn_dict[name].implementation = func
            yield self.fn_dict.pop(name)

    @override
    def generic_visit(self, node: AST) -> Iterator[OverloadCTX]:
        r"""Generic visit method."""
        for child in ast.iter_child_nodes(node):
            yield from self.visit(child)
        # yield all discovered functions
        yield from self.fn_dict.values()

    @override
    def visit_FunctionDef(self, node: FunctionDef) -> Iterator[OverloadCTX]:
        r"""Visit a function definition."""
        yield from self._add_fn(node)
        yield from OverloadVisitor(node, context=node)

    @override
    def visit_AsyncFunctionDef(self, node: AsyncFunctionDef) -> Iterator[OverloadCTX]:
        r"""Visit an async function definition."""
        yield from self._add_fn(node)
        yield from OverloadVisitor(node, context=node)

    @override
    def visit_ClassDef(self, node: ClassDef) -> Iterator[OverloadCTX]:
        r"""Visit a class definition."""
        yield from OverloadVisitor(node, context=node)


class _Bounds(NamedTuple):
    lineno: int
    col_offset: int
    end_lineno: int
    end_col_offset: int

    @classmethod
    def from_node(cls, node: AST, /, *, recursive: bool = False) -> Self:
        r"""Create bounds from an AST node."""
        lineno: float | int = float("inf")
        col_offset: float | int = float("inf")
        end_lineno: float | int = float("-inf")
        end_col_offset: float | int = float("-inf")

        for n in ast.walk(node):
            new_lineno = getattr(n, "lineno", float("inf"))
            new_col_offset = getattr(n, "col_offset", float("inf"))
            new_end_lineno = getattr(n, "end_lineno", float("-inf"))
            new_end_col_offset = getattr(n, "end_col_offset", float("-inf"))

            if (new_lineno is not None) and (new_col_offset is not None):
                if new_lineno < lineno:
                    lineno = new_lineno
                    col_offset = new_col_offset
                elif new_lineno == lineno:
                    col_offset = min(col_offset, new_col_offset)
            if (new_end_lineno is not None) and (new_end_col_offset is not None):
                if new_end_lineno > end_lineno:
                    end_lineno = new_end_lineno
                    end_col_offset = new_end_col_offset
                elif new_end_lineno == end_lineno:
                    end_col_offset = max(end_col_offset, new_end_col_offset)

            # finish after top node if not recursing
            if not recursive:
                break

        if isinstance(lineno, float):
            raise TypeError("Node has no starting line number.")
        if isinstance(col_offset, float):
            raise TypeError("Node has no starting column offset.")
        if isinstance(end_lineno, float):
            raise TypeError("Node has no ending line number.")
        if isinstance(end_col_offset, float):
            raise TypeError("Node has no ending column offset.")

        return cls(
            lineno=lineno,
            col_offset=col_offset,
            end_lineno=end_lineno,
            end_col_offset=end_col_offset,
        )

    def print(self, lines: list[str], /) -> None:
        for row in range(self.lineno - 1, self.end_lineno):
            if row == self.lineno - 1:
                print(f"ROW {row}: {lines[row][self.col_offset :]!r}")
            elif row == self.end_lineno - 1:
                print(f"ROW {row}: {lines[row][: self.end_col_offset]!r}")
            else:
                print(f"ROW {row}: {lines[row]!r}")


def patch_node(lines: list[str], old_node: AST, new_node: AST, /) -> list[str]:
    r"""Replace a node in the ast."""
    # determine the bounds of the old node
    patch = ast.unparse(new_node)
    if "\n" in patch:
        warnings.warn(
            "Multi-line patch detected. This is currently not supported.",
            stacklevel=2,
        )
        return lines

    # old_node.returns = None
    bounds = _Bounds.from_node(old_node, recursive=True)
    row = bounds.lineno - 1
    col = bounds.col_offset
    end_row = bounds.end_lineno - 1
    end_col = bounds.end_col_offset

    snippet = [
        lines[i][(col if i == row else None) : (end_col if i == end_row else None)]
        for i in range(row, end_row + 1)
    ]
    lines[row : end_row + 1] = [f"{lines[row][:col]}{patch}{lines[end_row][end_col:]}"]

    __logger__.debug(f"SELECTION: {snippet!r}")
    __logger__.debug(f"Patch : {patch!r}")
    __logger__.debug(f"AFTER: {lines[row : end_row + 1]}")

    return lines
