
"""
Semantic analysis and symbol table validation.
"""

from __future__ import annotations

import sys
import traceback
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from lark import Lark, Transformer, ParseTree, Tree

from ESL_AST_Nodes import *
from ESL_IR_Types import *
from config import POSITIVES, NEGATIVES, SPLITTER, GRAMMAR_PATH
from frontend import create_parser, get_blocks, print_block
from ESL_AST_Transformer import ESLTransformer
from utilities import SemanticError


# Windows-specific fix for UTF-8 output in the console.
if hasattr(sys.stdout, "reconfigure"):
	sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
	sys.stderr.reconfigure(encoding="utf-8")


ASSIGN_OPS = {"=", "+=", "-=", "*=", "/=", "%="}


@dataclass
class SemanticAnalysisContext:
	scope: Scope_Node
	types: ResolvedTypeTable
	return_t: Type_t | None
	return_ref_t: bool

	def child(self, **overrides) -> SemanticAnalysisContext:
		return SemanticAnalysisContext(
			scope=overrides.get("scope", self.scope),
			types=overrides.get("types", self.types),
			return_t=overrides.get("return_t", self.return_t),
			return_ref_t=overrides.get("return_ref_t", self.return_ref_t),
		)


class ValueCategory(Enum):
	UNKNOWN = auto()
	LVALUE = auto()
	RVALUE = auto()


# ============================================================
# Value categories
# ============================================================

def classify_expression(expr: Expression_Node, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> ValueCategory:
	"""Classifies an expression as an lvalue or an rvalue."""

	if isinstance(expr, VarRef_Node):
		return ValueCategory.LVALUE

	if isinstance(
		expr,
		(
			str,
			BinaryExpression_Node,
			UnaryExpression_Node,
			AssignExpression_Node,
			CastExpression_Node,
		),
	):
		return ValueCategory.RVALUE

	if isinstance(expr, (MemberAccess_Node, IndexExpression_Node)):
		return classify_expression(
			expr.target,
			func_table,
			current_scope,
			type_table,
		)

	if isinstance(expr, FuncCall_Node):
		return_t = expr.ir_type(func_table, current_scope, type_table)

		if isinstance(return_t, VoidType):
			return ValueCategory.UNKNOWN

		# A function returning a reference is represented by PointerType.
		if isinstance(return_t, PointerType):
			return ValueCategory.LVALUE

		return ValueCategory.RVALUE

	raise SemanticError(
		f"Unknown expression category: {type(expr).__name__}"
	)


def require_lvalue(expr: Expression_Node, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> None:
	category = classify_expression(
		expr,
		func_table,
		current_scope,
		type_table,
	)

	if category == ValueCategory.UNKNOWN:
		raise SemanticError("Unknown value category")

	if category == ValueCategory.RVALUE:
		raise SemanticError("Attempted to assign to an rvalue")


# ============================================================
# Types, scopes, identifiers
# ============================================================

def validate_type_node(node: Type_Node, types: ResolvedTypeTable, allow_void: bool = False, self_name: str | None = None) -> None:
	if not isinstance(node.typename, str):
		raise SemanticError("typename was not a str")

	if node.typename == "":
		raise SemanticError("typename was empty")

	if node.typename == "void":
		if not allow_void:
			raise SemanticError('typename was "void"')
	elif node.typename not in types.types and node.typename != self_name:
		raise SemanticError(
			f"type `{node.typename}` has not been declared"
		)

	for flag in ("inline", "static", "mut", "const", "reference"):
		if not isinstance(getattr(node, flag), bool):
			raise SemanticError(f"{flag} was not bool")

	if node.mut and node.const:
		raise SemanticError("const and mut are mutually exclusive")

	if node.array_size is not None:
		if type(node.array_size) is not int:
			raise SemanticError("array_size was not int or None")

		if node.reference:
			raise SemanticError(
				"array and reference types are mutually exclusive"
			)

		if node.array_size <= 0:
			raise SemanticError(
				"array types must have 1 or more elements"
			)


def validate_scope_node(node: Scope_Node) -> None:
	if not isinstance(node.variables, SymbolTable):
		raise SemanticError("variables was not a SymbolTable")

	for name, t in node.variables.items():
		if not isinstance(t, Type_t):
			raise SemanticError(
				f"symbol `{name}` was not mapped to a Type_t"
			)

	if not isinstance(node.debug_name, str):
		raise SemanticError("debug_name was not a str")

	if not isinstance(node.parent, (Scope_Node, type(None))):
		raise SemanticError("parent was not Scope_Node or None")


def validate_identifier(
	scope: Scope_Node,
	types: ResolvedTypeTable,
	symbol_id: str,
	type_node: Type_Node,
) -> None:
	"""Checks a declared name and registers it in the local scope."""

	if symbol_id is None:
		raise SemanticError("Identifier name was None")


	validate_type_node(type_node, types)

	# Shadowing is allowed, but duplicate declarations in the same
	# scope are not.
	if scope.find(symbol_id) is not None:
		raise SemanticError(
			f"Identifier `{symbol_id}` was declared more than once "
			"in this scope"
		)

	symbol_t = types.get(type_node.typename)

	if symbol_t is None:
		raise TypeError(f"Unknown type: {type_node.typename}")

	#scope.variables[symbol_id] = types.qualified_ir_type(type_node)
	scope.variables[symbol_id] = symbol_t



def resolve_type_node(
    node: Type_Node,
    type_table: ResolvedTypeTable,
) -> Type_t:
    resolved = type_table.get(node.typename)

    if resolved is None:
        raise TypeError(f"Unknown type: {node.typename}")

    if node.array_size is not None:
        resolved = ArrayType(resolved, node.array_size)

    if node.reference:
        resolved = PointerType(resolved)

    return resolved

def validate_declaration(
	node: Declaration_Node,
	func_table: FunctionTable,
	current_scope: Scope_Node,
	type_table: ResolvedTypeTable,
) -> None:

	
	print("\n--- DECLARATION DEBUG ---")
	print(repr(node))
	print("Declaration type:", repr(node.type))
	print("Declaration type class:", type(node.type).__name__)
	var_t = resolve_type_node(node.type, type_table)

	if var_t is None:
		raise TypeError(f"Unknown type: {node.type.typename}")

	init = (
		node.initializer
		if node.initializer is not None
		else None
	)

	if init is not None:
		# Validate the initializer before the name exists.
		# This makes `i64 x = x` fail.
		init_t = validate_expression(
			init,
			func_table,
			type_table,
			current_scope,
		)

		if node.type.reference:
			if not isinstance(var_t, PointerType):
				raise SemanticError(
					f"reference `{node.id}` did not resolve to a pointer"
				)

			expected = var_t.pointee

			if classify_expression(
				init,
				func_table,
				current_scope,
				type_table,
			) != ValueCategory.LVALUE:
				raise SemanticError(
					f"reference `{node.id}` must be bound to an lvalue"
				)
		else:
			expected = var_t

		if coerce(init_t, expected) is None:
			raise SemanticError(
				f"cannot initialize `{node.id}` of type {var_t} "
				f"from {init_t}"
			)

	validate_identifier(
		current_scope,
		type_table,
		node.id,
		node.type,
	)


# ============================================================
# Structs
# ============================================================

def validate_structure_member(
	types: ResolvedTypeTable,
	node: StructMember_Node,
	owner: str,
) -> None:
	validate_type_node(node.type, types, self_name=owner)

	if node.type.typename == owner and not node.type.reference:
		raise SemanticError(
			f"struct `{owner}`: member `{node.id.name}` contains "
			f"the struct by value; use `{owner}&`"
		)

def validate_structure_definition(
	types: ResolvedTypeTable,
	node: StructDefinition,
) -> None:
	raise NotImplementedError("Structures are not implemented (completely)")

	name = node.name

	if not isinstance(name, str):
		raise SemanticError("node.name was not a str")

	if types.get(name) is not None:
		raise SemanticError(
			f"struct `{name}` was already defined"
		)

	seen: set[str] = set()

	for member in node.members:
		member_name = member.id

		if member_name in seen:
			raise SemanticError(
				f"struct `{name}`: duplicate member "
				f"`{member_name}`"
			)

		seen.add(member_name)

		validate_structure_member(
			types,
			member,
			owner=name,
		)

	struct_t = node.to_structure(types)

	if struct_t is None:
		raise SemanticError(
			f"structure `{name}` is an empty type"
		)

	types.register(name, struct_t)




# ============================================================
# Expressions
# ============================================================

def validate_varref(
	scope: Scope_Node,
	node: VarRef_Node,
) -> None:
	if not isinstance(node.name, str):
		raise SemanticError("node.name was not a str")

	if node.name == "":
		raise SemanticError("Identifier name was empty")

	if scope.find_recursive(node.name) is None:
		raise SemanticError(
			f"symbol `{node.name}` was not declared"
		)


def validate_literal_node(node) -> None:

	if not isinstance(node, (str, int, float, bool)):
		raise SemanticError("Literal_Node held invalid value type")


def validate_unary_expression(
	node: UnaryExpression_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t:
	if not is_expression(node.operand):
		raise SemanticError("Unary operand was not an expression")

	validate_expression(
		node.operand,
		func_table,
		type_table,
		current_scope,
	)

	return current_scope.find_recursive()

def validate_binary_expression(
	node,
	func_table,
	type_table,
	current_scope,
):
	left_t = expression_ir_type(
		node.left, func_table, current_scope, type_table
	)
	right_t = expression_ir_type(
		node.right, func_table, current_scope, type_table
	)

	if node.operator in ASSIGN_OPS:
		require_lvalue(
			node.left,
			func_table,
			current_scope,
			type_table,
		)

		if not coerce(right_t, left_t):
			raise SemanticError(
				f"cannot assign {right_t} to {left_t}"
			)

		return left_t

	result_t = common_type(left_t, right_t)

	if result_t is None:
		raise SemanticError(
			f"invalid operands for `{node.operator}`: "
			f"{left_t} and {right_t}"
		)

	return result_t


def validate_assign_expression(
	node: AssignExpression_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t:
	if not is_expression(node.target):

		raise SemanticError("target was not an Expression_Node")

	if not is_expression(node.value):

		raise SemanticError("value was not an Expression_Node")

	validate_expression(
		node.target,
		func_table,
		type_table,
		current_scope,
	)

	validate_expression(
		node.value,
		func_table,
		type_table,
		current_scope,
	)

	require_lvalue(
		node.target,
		func_table,
		current_scope,
		type_table,
	)

	# Assignment uses the same typing rules as the binary assignment
	# operators.
	BinaryExpression_Node(
		node.operator,
		node.target,
		node.value,
	).ir_type(func_table, current_scope, type_table)

	return node.ir_type(func_table, current_scope, type_table)


def validate_member_access(
	node: MemberAccess_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t:
	if not is_expression(node.target):

		raise SemanticError("target was not an expression")

	validate_expression(
		node.target,
		func_table,
		type_table,
		current_scope,
	)

	# Member access is intentionally unimplemented for now.
	raise SemanticError("member access is not implemented yet")


def validate_index_expression(
	node: IndexExpression_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t:
	target_t = validate_expression(
		node.target,
		func_table,
		type_table,
		current_scope,
	)

	index_t = validate_expression(
		node.index,
		func_table,
		type_table,
		current_scope,
	)

	if not is_int(index_t):
		raise SemanticError(
			f"array index must be an integer, got {index_t}"
		)

	if isinstance(node.index, int) and isinstance(target_t, ArrayType) and not 0 <= node.index < target_t.count:
		raise SemanticError(
			f"index {node.index.value} is out of bounds for {target_t}"
		)

	return node.ir_type(func_table, current_scope, type_table)

def validate_func_call(
	node: FuncCall_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t:

	arg_types = []

	if node.args is not None:
		for arg in node.args.args:
			arg_types.append(
				validate_expression(
					arg,
					func_table,
					type_table,
					current_scope,
				)
			)



	entry = func_table.resolve(
		node.callee,
		arg_types,
	)

	node.function_entry = entry

	return entry.return_t

def validate_cast_expression(
	node: CastExpression_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t:
	if node.new_type not in type_table.types:
		raise SemanticError(
			f"type `{node.new_type}` does not exist"
		)

	source_t = validate_expression(
		node.target,
		func_table,
		type_table,
		current_scope,
	)

	target_t = type_table.get(node.new_type)

	result = coerce(source_t, target_t)

	if result is None:
		raise SemanticError(
			f"type `{source_t}` is not convertible to "
			f"type `{target_t}`"
		)

	return result

def validate_expression(
	node: Expression_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
) -> Type_t | int | float | str | bool:
	match node:
		

		case VarRef_Node():
			validate_varref(current_scope, node)
			result = node.ir_type(func_table, current_scope, type_table)

		case UnaryExpression_Node():
			result = validate_unary_expression(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case BinaryExpression_Node():
			result = validate_binary_expression(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case AssignExpression_Node():
			result = validate_assign_expression(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case MemberAccess_Node():
			result = validate_member_access(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case IndexExpression_Node():
			result = validate_index_expression(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case FuncCall_Node():
			result = validate_func_call(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case CastExpression_Node():
			result = validate_cast_expression(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case bool():
			validate_literal_node(node)
			result = bool_t

		case int():
			validate_literal_node(node)
			result = i32_t

		case float():
			validate_literal_node(node)
			result = f64_t

		case str():
			validate_literal_node(node)
			result = ArrayType(u8_t, len(node.encode()) + 1)

		case _:
			print(node)
			raise SemanticError(
				f"Unknown expression node: {type(node).__name__}"
			)

		


	if not isinstance(result, (int, float, str, Type_t)):
		raise SemanticError(
			f"{type(node).__name__} resolved to {result!r}, "
			f"expected a Python type or Type_t"
		)

	return result


# ============================================================
# Statements
# ============================================================

def __validate_condition(
	expr: Expression_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node,
	what: str,
) -> None:
	t = validate_expression(
		expr,
		func_table,
		type_table,
		current_scope,
	)

	if not is_truthy(t):
		raise SemanticError(
			f"`{what}` condition must be a bool or integer, got {t}"
		)


def validate_block(
	node: StatementBlock_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	loop_depth: int,
	return_t: Type_t | None,
	return_ref_t: bool,
) -> None:
	"""
	Validates a block in the supplied scope.

	The function body's top-level block shares its scope with the
	parameters. Nested blocks receive child scopes from their callers.
	"""

	if not isinstance(node.statements, list):
		raise SemanticError("block statements was not a list")

	if current_scope is None:
		current_scope = Scope_Node("block", None)

	node.current_scope = current_scope

	for stmt in node.statements:
		validate_statement(
			stmt,
			func_table,
			type_table,
			current_scope,
			loop_depth,
			return_t,
			return_ref_t,
		)


def validate_if_statement(
	node: IfStatement_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	loop_depth: int,
	return_t: Type_t | None,
	return_ref_t: bool,
) -> None:
	scope = Scope_Node("if", current_scope)

	validate_expression(
		node.condition,
		func_table,
		type_table,
		current_scope,
	)

	# An if statement does not increase loop depth.
	validate_statement(
		node.then_block,
		func_table,
		type_table,
		scope,
		loop_depth,
		return_t,
		return_ref_t,
	)

	if node.else_clause is not None:
		validate_statement(
			node.else_clause,
			func_table,
			type_table,
			scope,
			loop_depth,
			return_t,
			return_ref_t,
		)


def validate_while_statement(
	node: WhileStatement_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	loop_depth: int,
	return_t: Type_t | None,
	return_ref_t: bool,
) -> None:
	scope = Scope_Node("while", current_scope)

	validate_expression(
		node.condition,
		func_table,
		type_table,
		scope,
	)

	validate_statement(
		node.body,
		func_table,
		type_table,
		scope,
		loop_depth + 1,
		return_t,
		return_ref_t,
	)

	node.locals = getattr(node.body, "current_scope", None)


def validate_for_statement(
	node: ForStatement_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	loop_depth: int,
	return_t: Type_t | None,
	return_ref_t: bool,
) -> None:
	# The loop header gets its own scope, so a declaration in the
	# initializer does not leak outside the loop.
	scope = Scope_Node("for", current_scope)
	init = node.init

	if isinstance(init, Declaration_Node):
		validate_declaration(
			init,
			func_table,
			scope,
			type_table,
		)
	elif init is not None:
		validate_statement(
			init,
			func_table,
			type_table,
			scope,
			loop_depth,
			return_t,
			return_ref_t
		)

	cond = node.condition

	if cond is not None:
		validate_expression(
			cond,
			func_table,
			type_table,
			scope,
		)

	if node.step is not None:
		validate_expression(
			node.step,
			func_table,
			type_table,
			scope,
		)

	validate_block	(
		node.body,
		func_table,
		type_table,
		scope,
		loop_depth+1,
		return_t,
		return_ref_t
	)

def validate_return_statement(
	node: ReturnStatement_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	return_t: Type_t | None,
	return_ref_t: bool,
) -> None:
	if return_t is None:
		raise SemanticError("`return` outside of a function")

	if node.value is None:
		if not isinstance(return_t, VoidType):
			raise SemanticError(
				f"function must return a value of type {return_t}"
			)
		return

	if isinstance(return_t, VoidType):
		raise SemanticError(
			"void function cannot return a value"
		)

	value_t = validate_expression(
		node.value,
		func_table,
		type_table,
		current_scope,
	)

	if return_ref_t:
		if not isinstance(return_t, PointerType):
			raise SemanticError(
				"reference return type did not resolve to a pointer"
			)

		expected = return_t.pointee

		if classify_expression(
			node.value,
			func_table,
			current_scope,
			type_table,
		) != ValueCategory.LVALUE:
			raise SemanticError(
				"a function returning a reference must return an lvalue"
			)
	else:
		expected = return_t

	if coerce(value_t, expected) is None:
		raise SemanticError(
			f"cannot return {value_t} from a function returning {return_t}"
		)


def validate_statement(
	node: Statement_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	loop_depth: int,
	return_t: Type_t | None,
	return_ref_t: bool,
) -> None:
	match node:
		case Declaration_Node():
			validate_declaration(
				node,
				func_table,
				current_scope,
				type_table,
			)

		case ExpressionStatement_Node():
			validate_expression(
				node.expression,
				func_table,
				type_table,
				current_scope,
			)

		case StatementBlock_Node():
			# A nested block introduces a child scope.
			scope = Scope_Node("block", current_scope)

			validate_block(
				node,
				func_table,
				type_table,
				scope,
				loop_depth,
				return_t,
				return_ref_t,
			)

		case IfStatement_Node():
			validate_if_statement(
				node,
				func_table,
				type_table,
				current_scope,
				loop_depth,
				return_t,
				return_ref_t,
			)

		case WhileStatement_Node():
			validate_while_statement(
				node,
				func_table,
				type_table,
				current_scope,
				loop_depth,
				return_t,
				return_ref_t,
			)

		case ForStatement_Node():
			validate_for_statement(
				node,
				func_table,
				type_table,
				current_scope,
				loop_depth,
				return_t,
				return_ref_t,
			)

		case ReturnStatement_Node():
			validate_return_statement(
				node,
				func_table,
				type_table,
				current_scope,
				return_t,
				return_ref_t,
			)

		case BreakStatement_Node():
			if loop_depth == 0:
				raise SemanticError("`break` outside of a loop")

		case ContinueStatement_Node():
			if loop_depth == 0:
				raise SemanticError("`continue` outside of a loop")

		case AssignExpression_Node():
			validate_assign_expression(
				node,
				func_table,
				type_table,
				current_scope,
			)

		case _:
			print(node)
			raise SemanticError(
				f"Unknown statement node: {type(node).__name__}"
			)


def always_returns(node: Statement_Node | None) -> bool:
	"""Conservative check that every path through the node returns."""

	match node:
		case ReturnStatement_Node():
			return True

		case StatementBlock_Node():
			# A block returns if any statement guarantees that control
			# cannot proceed beyond it.
			return any(
				always_returns(statement)
				for statement in node.statements
			)

		case IfStatement_Node():
			return (
				node.else_clause is not None
				and always_returns(node.then_block)
				and always_returns(node.else_clause)
			)

		case _:
			# Loops may execute zero times.
			return False


# ============================================================
# Functions and programs
# ============================================================

def validate_function(
	node: FunctionDefinition_Node,
	func_table: FunctionTable,
	type_table: ResolvedTypeTable,
	current_scope: Scope_Node | None,
	loop_depth: int,
	return_t: Type_t | None = None,
	return_ref_t: bool | None = None,
) -> None:
	if node.body is None:
		return

	if current_scope is None:
		raise SemanticError("function validation requires a parent scope")

	if return_t is None:
		validate_type_node(
			node.return_type,
			type_table,
			allow_void=True,
		)

		#return_t = type_table.qualified_ir_type(node.return_type)

		return_t = node.return_type.ir_type(None,current_scope, type_table)


	if return_ref_t is None:
		return_ref_t = node.return_type.reference

	name = node.name

	# Parameters and the body's top-level locals share one scope.
	scope = Scope_Node(name, current_scope)

	for param in node.parameters:
		validate_identifier(
			scope,
			type_table,
			param.name,
			param.type,
		)

	validate_block(
		node.body,
		func_table,
		type_table,
		scope,
		loop_depth,
		return_t,
		return_ref_t,
	)

	if not isinstance(return_t, VoidType) and not always_returns(node.body):
		raise SemanticError(
			f"function `{name}`: not all code paths return a value"
		)


@dataclass
class ProgramAnalysisState:
	types: ResolvedTypeTable
	functions: FunctionTable
	module: Any
	global_scope: Scope_Node


class SemanticValidationResult:
	def __init__(
		self,
		parse_tree: ParseTree | None = None,
		AST: Tree | None = None,
		exception_t: type | None = None,
		message: str | None = None,
	):
		self.type = (
			exception_t.__name__
			if exception_t is not None
			else None
		)
		self.message = message or ""
		self.parse_tree = parse_tree
		self.AST = AST

	def __bool__(self) -> bool:
		return self.type is None


def validate_program(
	program: Program_Node,
	types: ResolvedTypeTable,
	functions: FunctionTable,
	global_scope: Scope_Node,
) -> None:
	if not isinstance(program, Program_Node):
		raise SemanticError(
			f"expected a Program_Node, got {type(program).__name__}"
		)

	if types is None:
		raise SemanticError("types was None")

	if functions is None:
		raise SemanticError("functions was None")

	structs: list[StructDefinition] = []
	funcs: list[FunctionDefinition_Node] = []
	decls: list[Declaration_Node] = []

	for entry in program.entries:
		match entry:
			case StructDefinition():
				structs.append(entry)

			case FunctionDefinition_Node():
				funcs.append(entry)

			case Declaration_Node():
				decls.append(entry)

			case _:
				raise SemanticError(
					f"Unexpected top-level node: {type(entry).__name__}"
				)

	# Register structures before functions and globals so their types
	# are available to signatures and declarations.
	for struct in structs:
		validate_structure_definition(types, struct)

	# Register all functions before validating bodies so functions can
	# call other functions regardless of source order.
	for function in funcs:
		register_function(functions, function, types)

	for declaration in decls:
		validate_declaration(
			declaration,
			functions,
			global_scope,
			types,
		)

	for function in funcs:
		validate_function(
			function,
			functions,
			types,
			global_scope,
			0,
		)

	program.globals = global_scope


# ============================================================
# Frontend entry point
# ============================================================

def validate(
	src: str,
	parser: Lark,
	transformer: Transformer,
	functions: FunctionTable,
	types: ResolvedTypeTable,
	name: str = "program",
) -> SemanticValidationResult:
	parse_tree = None
	ast = None

	try:
		global_scope = Scope_Node("globals", None)

		parse_tree = parser.parse(src)
		ast = transformer.transform(parse_tree)

		validate_program(
			ast,
			types,
			functions,
			global_scope,
		)

		return SemanticValidationResult(
			parse_tree,
			ast,
			None,
			(
				f"globals: {global_scope}\n\n"
				f"functions: {functions}"
			),
		)

	except Exception as error:
		raise
		return SemanticValidationResult(
			parse_tree,
			ast,
			type(error),
			str(error),
		)




if __name__ == "__main__":

	blocks = get_blocks(POSITIVES, NEGATIVES, SPLITTER)

	

	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()

	passed = 0
	failed = 0

	for index, block in enumerate(blocks):
		tokens = None
		parse_tree = None
		AST = None
		did_pass = False
		err = None

		try:
			tokens = list(parser.lex(block.text))
			parse_tree = parser.parse(block.text)
			AST = transformer.transform(parse_tree)

			validate(
				block.text,
				parser,
				transformer,
				FunctionTable(),
				ResolvedTypeTable(
					unresolved_types=[],
					primitive_types=primitive_types,
				)
			)

			did_pass = True

		except Exception as exception:
			if block.pass_expected:
				raise
			err = exception

		print_block(
			block.text,
			tokens,
			parse_tree,
			AST,
			block.pass_expected,
			did_pass,
			err
		)

		# Compare actual result against expected result.
		if did_pass == block.pass_expected:
			passed += 1
		else:
			failed += 1

	print("=" * 60)
	print(f"Tests passed: {passed}/{len(blocks)}")
	print(f"Tests failed: {failed}/{len(blocks)}")
