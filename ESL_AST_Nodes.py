
"""
Defines AST Nodes for Entity Shader Language.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ESL_IR_Types import *
from utilities import SemanticError

# ============================================================
# Local scope
# ============================================================

class SymbolTable(dict[str, Type_t]):
	"""Maps locally declared identifiers to their semantic types."""
	pass


def expression_ir_type(node, func_table, current_scope, type_table):
	if isinstance(node, Expression_Node):
		return node.ir_type(func_table, current_scope, type_table)

	if isinstance(node, bool):
		return bool_t
	if isinstance(node, int):
		return i32_t
	if isinstance(node, float):
		return f64_t

	raise SemanticError(f"cannot infer expression type from {type(node).__name__}")



# ============================================================
# Constants
# ============================================================


# not currently in use, but I'll get to it eventually!!!
@dataclass
class ConstantLiteral:
	pass

class ConstantLiteralInteger(ConstantLiteral):
	value: int

	def __init__(self, value: int):
		if not isinstance(value, int):
			raise ValueError("Value was not int")
		self.value = value

class ConstantLiteralFloat(ConstantLiteral):
	value: float

	def __init__(self, value: float):
		if not isinstance(value, float):
			raise ValueError("Value was not float")
		self.value = value

class ConstantLiteralString(ConstantLiteral):
	value: str

	def __init__(self, value: str):
		if not isinstance(value, str):
			raise ValueError("Value was not str")
		self.value = value




# ============================================================
# Roots
# ============================================================

@dataclass
class AST_Node:
	line: int | None = field(default=None, kw_only=True, repr=False)
	column: int | None = field(default=None, kw_only=True, repr=False)




class Expression_Node(AST_Node):
	"""Anything that evaluates to a value."""
	
	@abstractmethod
	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		raise NotImplementedError(f"{type(self).__name__} does not implement ir_type")



class Statement_Node(AST_Node):
	"""Anything that can appear in a block."""


class TopLevel_Node(AST_Node):
	"""Anything that can appear at file scope."""


class TypeSuffix_Node(AST_Node):
	"""&, [N]"""


class Tag_Node(AST_Node):
	"""Qualifier keywords."""


# ============================================================
# Names
# ============================================================

#@dataclass
#class str(AST_Node):
#	"""A name being declared."""
#	name: str


@dataclass
class VarRef_Node(Expression_Node):
	"""A name being used."""

	name: str
	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		#raise
		t = current_scope.find_recursive(self.name)
		if t is None:
			raise SemanticError(f"undefined symbol `{self.name}`")
		return t



# ============================================================
# Types
# ============================================================

@dataclass
class ReferenceFlag_Node(TypeSuffix_Node):
	pass


@dataclass
class ArraySpan_Node(TypeSuffix_Node):
	size: int


@dataclass
class ConstTag_Node(Tag_Node):
	pass


@dataclass
class StaticTag_Node(Tag_Node):
	pass


@dataclass
class MutTag_Node(Tag_Node):
	pass


@dataclass
class InlineTag_Node(Tag_Node):
	pass


@dataclass
class VirtualTag_Node(Tag_Node):
	pass


@dataclass
class Type_Node(AST_Node):
	typename: str = "void"
	inline: bool = False
	static: bool = False
	mut: bool = False
	const: bool = False
	reference: bool = False
	array_size: int | None = None
	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		assert isinstance(type_table, ResolvedTypeTable), "type_table was not a ResolvedTypeTable"

		base_t = type_table.get(self.typename)


		if base_t is None:
			raise TypeError(f"Unknown type: {self.typename}")

		if base_t is void_t:
			return void_t

		if isinstance(self.array_size, int):
			return ArrayType(base_t, self.array_size)

		if self.reference:
			return PointerType(base_t)

		# here we'd copy base_t, qualify it, and return that, but that's not important rn

		return base_t


# ============================================================
# Expressions
# ============================================================

#@dataclass
#class Literal_Node(Expression_Node):
#	value: str | int | float | bool
#
#	def ir_type(self, func_table: "FunctionTable", current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
#		return type(self.value)




@dataclass
class UnaryExpression_Node(Expression_Node):
	operator: str
	operand: Expression_Node

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		if self.operator in ("~", "!"):
			return bool_t
		return self.operand.ir_type(func_table, current_scope, type_table)
@dataclass
class BinaryExpression_Node(Expression_Node):
	operator: str
	left: Expression_Node
	right: Expression_Node
	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		lt = expression_ir_type(self.left, func_table, current_scope, type_table)
		rt = expression_ir_type(self.right, func_table, current_scope, type_table)
		op = self.operator

		def fail(msg: str):
			raise SemanticError(f"operator `{op}`: {msg}")

		def both(pred, what: str):
			if not pred(lt): fail(f"left operand was of type {lt}, expected {what}")
			if not pred(rt): fail(f"right operand was of type {rt}, expected {what}")

		if op == "=":
			if not is_convertible_to(rt, lt): fail(f"{rt} is not convertible to {lt}")
			return void_t

		if op in ("+=", "-=", "*=", "/=", "%="):
			both(is_numeric, "integer or float")
			if not is_convertible_to(rt, lt): fail(f"{rt} is not convertible to {lt}")
			return lt								   # compound assignment never widens the target

		if op in ("||", "&&"):
			both(is_truthy, "bool or integer")
			return bool_t

		if op in ("<<", ">>"):
			both(is_int, "integer")
			return lt								   # shifts keep the left operand's type

		if op in ("|", "^", "&"):
			both(is_int, "integer")
			return common_type(lt, rt)

		if op in ("==", "!=", "<=", "<", ">=", ">"):
			both(lambda t: is_numeric(t) or is_bool(t), "integer, float, or bool")
			return bool_t								 # operands are promoted to common_type, result is bool

		if op in ("+", "-", "*", "/", "%"):
			both(is_numeric, "integer or float")
			return common_type(lt, rt)

		fail("unsupported operator")


@dataclass
class CastExpression_Node(Expression_Node):
	new_type: str
	target: Expression_Node

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		if self.new_type in type_table:
			return type_table[self.new_type]
		return void_t
	


@dataclass
class AssignExpression_Node(Expression_Node):
	operator: str
	target: Expression_Node
	value: Expression_Node

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		return void_t if self.operator == "=" else self.target.ir_type(func_table, current_scope, type_table)

@dataclass
class MemberAccess_Node(Expression_Node):
	target: Expression_Node
	member: str

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: ResolvedTypeTable) -> Type_t:
		t = self.target.ir_type(func_table, current_scope, type_table)
		if isinstance(t, PointerType):	  # auto-deref references
			t = t.pointee
		if not isinstance(t, dict):
			raise SemanticError(f"type {t} has no members")
		return type_table.member_type("vec3",t, self.member)   # raises SemanticError if absent

@dataclass
class IndexExpression_Node(Expression_Node):
	target: Expression_Node
	index: Expression_Node

	def ir_type(self, func_table, current_scope, type_table):
		t = self.target.ir_type(func_table, current_scope, type_table)

		print(f"Index target: {self.target}")
		print(f"Resolved target type: {t!r}")
		print(f"Resolved target type class: {type(t).__name__}")

		if isinstance(t, ArrayType):
			return t.element_type

		if isinstance(t, ir.PointerType):
			return t.pointee

		raise SemanticError(f"type {t} cannot be indexed")

@dataclass
class ArgumentList_Node(AST_Node):
	args: list[Expression_Node] = field(default_factory=list)


@dataclass
class FuncCall_Node(Expression_Node):
	callee: str
	args: ArgumentList_Node = field(
		default_factory=ArgumentList_Node
	)
	function_entry: FunctionTableEntry | None = None

	def ir_type(
		self,
		func_table: FunctionTable,
		current_scope: Scope_Node,
		type_table: ResolvedTypeTable,
	) -> Type_t:
		
		print(func_table.items.keys())
		arg_types = [
			
			expression_ir_type(arg, func_table, current_scope, type_table)
			for arg in self.args.args
		]

		fn = func_table.resolve(self.callee, arg_types)

		if fn is None:
			raise SemanticError(
				f"Could not resolve function `{self.callee}`"
			)

		self.function_entry = fn
		return fn.return_t


# ============================================================
# Statements
# ============================================================


@dataclass
class Declaration_Node(Statement_Node, TopLevel_Node):
	type: Type_Node
	id: str
	initializer: Expression_Node | str | int | float | None = None


@dataclass
class ExpressionStatement_Node(Statement_Node):
	expression: Expression_Node


@dataclass
class StatementBlock_Node(Statement_Node):
	statements: list[Statement_Node]
	parent: Scope_Node
	scope: dict[str, None] = field(default_factory=dict)


@dataclass
class ContinueStatement_Node(Statement_Node):
	pass


@dataclass
class BreakStatement_Node(Statement_Node):
	pass


@dataclass
class IfStatement_Node(Statement_Node):
	condition: Expression_Node
	then_block: StatementBlock_Node
	else_clause: StatementBlock_Node


@dataclass
class WhileStatement_Node(Statement_Node):
	condition: Expression_Node
	body: StatementBlock_Node
	locals: Scope_Node | None = None


@dataclass
class ForInitializer_Node(Expression_Node):
	init: Expression_Node


@dataclass
class ForConditional_Node(Expression_Node):
	cond: Expression_Node


@dataclass
class ForStep_Node(Expression_Node):
	step: Expression_Node


@dataclass
class ForStatement_Node(Statement_Node):
	init: ForInitializer_Node
	condition: ForConditional_Node
	step: ForStep_Node
	body: StatementBlock_Node


@dataclass
class ReturnStatement_Node(Statement_Node, Expression_Node):

	value: Expression_Node | None = None


# ============================================================
# Decorators
# ============================================================

@dataclass
class DecoratorType_Node(AST_Node):
	name: str


@dataclass
class DecoratorValue_Node(AST_Node):
	value: str


@dataclass
class Decorator_Node(AST_Node):
	type: str
	args: ArgumentList_Node | DecoratorValue_Node | None = None

	def __repr__(self):
		args = (
			", ".join(repr(arg) for arg in self.args.args)
			if self.args is not None
			else ""
		)

		return f"@{self.type}({args})"


@dataclass
class DecoratorList(AST_Node):
	decorators: list[Decorator_Node]


# ============================================================
# Top-level definitions
# ============================================================

@dataclass
class Parameter_Node(AST_Node):
	type: Type_Node
	name: str


@dataclass
class ParameterList_Node(AST_Node):
	parameters: list[Parameter_Node]


@dataclass
class FunctionDefinition_Node(TopLevel_Node):
	return_type: Type_Node
	name: str
	parameters: list[Parameter_Node]
	body: StatementBlock_Node
	decorators: list[Decorator_Node] = field(default_factory=list)


@dataclass
class StructMember_Node(AST_Node):
	type: Type_Node
	id: str
	initializer: Initializer_Node | None = None


@dataclass
class StructDefinition(TopLevel_Node):
	name: str
	members: list[StructMember_Node]
	virtual: bool = False
	decorators: list[Decorator_Node] = field(default_factory=list)

	def to_structure2(self, types: ResolvedTypeTable) -> dict[str, tuple[int, Type_t, Expression_Node | None]]:
		"""
		Produces structure member metadata.

		Each entry maps a member name to:
			(member index, member Type_t, optional initializer)

		LLVM layout is handled later by StructureType.
		"""

		result: dict[
			str,
			tuple[int, Type_t, Expression_Node | None],
		] = {}

		if self.members is None:
			return None

		for index, member in enumerate(self.members):
			
			member_t = types.get(member.type.typename)

			if member_t is None:
				raise TypeError(f"Unknown type: {member.type.typename}") 
			#member_t = types.qualified_ir_type(member.type)

			initializer = (
				member.initializer.expression
				if member.initializer is not None
				else None
			)

			result[member.id] = (
				index,
				member_t,
				initializer,
			)

		return result


@dataclass
class Program_Node(AST_Node):
	entries: list[TopLevel_Node] = field(default_factory=list)
	globals: Scope_Node | None = None

	def children(self) -> list[TopLevel_Node]:
		return self.entries


# ============================================================
# Scopes
# ============================================================

class Scope_Node:
	variables: SymbolTable
	debug_name: str
	parent: Scope_Node | None

	def find(self, key: str) -> Type_t | None:
		return self.variables.get(key)

	def find_recursive(self, key: str) -> Type_t | None:
		if (t := self.find(key)) is not None:
			return t

		return (
			self.parent.find_recursive(key)
			if self.parent is not None
			else None
		)

	def __init__(
		self,
		name: str,
		parent: Scope_Node | None,
	):
		self.variables = SymbolTable()
		self.debug_name = name
		self.parent = parent




def is_expression(node: Expression_Node | int | float | str):
	return isinstance(node, (Expression_Node, int, float, str))
