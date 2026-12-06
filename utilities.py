from collections.abc import Sequence
from dataclasses import fields, is_dataclass
from typing import TypeAlias

from lark import Tree, Token # type: ignore[import-not-found]


Node: TypeAlias = object
Child: TypeAlias = tuple[str | None, Node]
Children: TypeAlias = tuple[str, list[Child]]

POSITION_FIELDS = {"line", "column"}


def children(
    node: Node,
    show_positions: bool = False,
) -> Children | None:
    """Return (title, [(field_name | None, child), ...]) for containers."""

    if isinstance(node, Tree):
        return str(node.data), [(None, child) for child in node.children]

    if isinstance(node, Token):
        return None

    if is_dataclass(node) and not isinstance(node, type):
        return type(node).__name__, [
            (field.name, getattr(node, field.name))
            for field in fields(node)
            if show_positions or field.name not in POSITION_FIELDS
        ]

    if isinstance(node, (list, tuple)):
        return type(node).__name__, [
            (f"[{i}]", child) for i, child in enumerate(node)
        ]

    if isinstance(node, dict):
        return "dict", [
            (repr(key), value) for key, value in node.items()
        ]

    if hasattr(node, "__dict__") and not isinstance(
        node, (str, bytes, int, float, bool)
    ):
        print("vars: ", vars(node), "\n")
        return type(node).__name__, list(vars(node).items())

    return None


def leaf(node: Node) -> str:
    if isinstance(node, Token):
        return f"{node.type}({node.value!r})"
    return repr(node)


def render(
    node: Node,
    name: str | None,
    prefix: str,
    is_last: bool,
    is_root: bool,
    out: list[str],
    show_positions: bool,
    hide_none: bool,
) -> None:
    connector = "" if is_root else ("└─ " if is_last else "├─ ")
    label = f"{name}: "

    # Custom pretty-print protocol
    pretty = getattr(node, "pretty", None)
    if callable(pretty):
        out.append(f"{prefix}{connector}{label}{pretty()}")
        return

    kids = children(node, show_positions)

    if kids is None or not kids[1]:
        text = leaf(node) if kids is None else f"{kids[0]} (empty)"
        out.append(f"{prefix}{connector}{label}{text}")
        return

    title, items = kids

    if hide_none:
        items = [
            (child_name, child)
            for child_name, child in items
            if child is not None
        ]

        if not items:
            out.append(f"{prefix}{connector}{label}{title} (empty)")
            return

    out.append(f"{prefix}{connector}{label}{title}")

    child_prefix = prefix + (
        "" if is_root else ("   " if is_last else "│  ")
    )

    for i, (child_name, child) in enumerate(items):
        render(
            child,
            child_name,
            child_prefix,
            i == len(items) - 1,
            False,
            out,
            show_positions,
            hide_none,
        )


def pretty_ast(
    node: Node,
    show_positions: bool = False,
    hide_none: bool = False,
) -> str:
    out: list[str] = []
    render(node, None, "", True, True, out, show_positions, hide_none)
    return "\n".join(out)


from llvmlite import ir

def stringify_ir_type(T: ir.Type) -> str:
    match T:
        case ir.IntType():
            return f"i{T.width}"
        case ir.FloatType():
            return "f32"
        case ir.DoubleType():
            return "f64"
        case _:
            return str(T)




	
	#return f"{name}({', '.join(map(str, arg_types))})"


class SemanticError(Exception):
	''' Semantic analysis error. '''


#from ast_nodes import Type_Node

#def get_func_signature(name: Identifier_Node, parameters: list[Parameter_Node], types: TypeTable) -> str:
	# return type deliberately excluded: no overloading by return type
#	return func_signature(name.name, [qualified_ir_type(p.type, types) for p in parameters])
