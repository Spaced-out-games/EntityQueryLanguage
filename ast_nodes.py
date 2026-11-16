"""
	Defines AST Nodes for Entity Query Language
"""
from __future__ import annotations   # lets annotations reference classes defined later
from typing import Any

from dataclasses import dataclass, field, replace
from abc import abstractmethod

from type_implementation import FunctionTable
from type_implementation import TypeTable
from lark import Lark, Transformer
from llvmlite import ir

class SemanticError(Exception):
	''' Semantic analysis error. '''

# ============================================================
# Roots
# ============================================================
@dataclass
class AST_Node:
	# kw_only so subclasses can still have required fields (Python 3.10+)
	line: int | None = field(default=None, kw_only=True, repr=False)
	column: int | None = field(default=None, kw_only=True, repr=False)


class Expression_Node(AST_Node):
	"""Anything that evaluates to a value."""
	@abstractmethod
	def typename(self: Expression_Node, **context: dict[str, Any]) -> str:
		""" Gets the type of this expression """

	
class Statement_Node(AST_Node):   """Anything that can appear in a block."""
class TopLevel_Node(AST_Node):	"""Anything that can appear at file scope."""
class TypeSuffix_Node(AST_Node):  """&, [N]"""
class Tag_Node(AST_Node):		 """Qualifier keywords."""


# ============================================================
# Names
# ============================================================
# NOTE: Only ever used in declarations and struct members!
@dataclass
class Identifier_Node(AST_Node):		  # a name being *declared*
	name: str

	def pretty(self) -> str:
		return f'"{self.name}"'

	def typename(self, **context: dict[str, Any]) -> str:
		# Perform symbol-lookup to find the type of this identifier
		assert "current_scope" in context, "VarRef_Node::typename expected current_scope as a keyword argument"
		current_scope = context["current_scope"]

		
		assert isinstance(current_scope, Scope_Node), "VarRef_Node::typename expected current_scope keyword argument to be a Scope_Node"

		return current_scope.find_recursive(self.name)
@dataclass
class VarRef_Node(Expression_Node):		# a name being *used*
	name: str

	def __repr__(self: VarRef_Node) -> str:
		return f'Symbol("{self.name}")'

	def typename(self: VarRef_Node, **context: dict[str, Any]) -> str:
		# Perform symbol-lookup to find the type of this identifier
		assert "current_scope" in context, "VarRef_Node::typename expected current_scope as a keyword argument"
		current_scope = context["current_scope"]

		
		assert isinstance(current_scope, Scope_Node), "VarRef_Node::typename expected current_scope keyword argument to be a Scope_Node"

		return current_scope.find_recursive(self.name)




# ============================================================
# Types
# ============================================================
@dataclass
class ReferenceFlag_Node(TypeSuffix_Node): pass

@dataclass
class ArraySpan_Node(TypeSuffix_Node):
	size: int

@dataclass
class ConstTag_Node(Tag_Node): pass
@dataclass
class StaticTag_Node(Tag_Node): pass
@dataclass
class MutTag_Node(Tag_Node): pass
@dataclass
class InlineTag_Node(Tag_Node): pass
@dataclass
class VirtualTag_Node(Tag_Node): pass

@dataclass
class Type_Node(AST_Node):
	typename: str = "void"
	inline: bool = False
	static: bool = False
	mut: bool = False
	const: bool = False
	reference: bool = False
	array_size: int | None = None


	def pretty(self) -> str:
		qualifiers = [
			name for name in ("static", "inline", "mut", "const")
			if getattr(self, name)
		]

		result = " ".join(qualifiers + [self.typename or "???"])

		if self.array_size is not None:
			result += f"[{self.array_size}]"

		if self.reference:
			result += "&"

		return result

	def __repr__(self) -> str:
		return self.pretty()

	# Removes all type qualifications
	def decay_t(self) -> Type_Node:
		return replace(self, inline=False, static=False, mut=False, const=False, reference=False)

	# Get the qualified typename
	def qualified_typename(self) -> str:
		return f"{"static" * self.static} {"inline" * self.inline} {"const" * self.const} {"mut" * self.mut} {self.typename}{"&"*self.reference}{f"[{self.array_size}]" if self.array_size else ""}"




from dataclasses import dataclass
from dataclasses import field

#from typeinfo import *







def get_func_signature(decorators: list['Decorator_Node'], return_type: Type_Node, name: Identifier_Node, parameters: list[Parameter_Node]) -> str:

	# function signature is callee's typename + arg types. We don't include the return type in the signature, because we don't want to allow function overloading by return type.
	function_name = name.name
	signature = f"{function_name}({', '.join(param.type.typename for param in parameters)}))"
	return signature		



			


# ============================================================
# Expressions
# ============================================================
@dataclass
class Literal_Node(Expression_Node):
	value: str | int | float | bool

	def pretty(self) -> str:
		if isinstance(self.value, int):
			return f"{self.value}"
		elif isinstance(self.value, float):
			return f"{self.value}f"
		elif isinstance(self.value, str):
			return f'"{self.value}"'
		elif isinstance(self.value, bool):
			if self.value:
				return "true"
			return "false"
		assert False, "Literal_Node expression has illegal primitive type"
		return "<invalid literal type>"

	def __repr__(self, **context: dict[str, Any]) -> str:
		return self.pretty()


	def typename(self, **context: dict[str, Any]) -> str:
		if isinstance(self.value, int):
			return "i64"
		elif isinstance(self.value, float):
			return "f64"
		elif isinstance(self.value, str):
			return f"char[{len(self.value)}]"
		elif isinstance(self.value, bool):
			return "bool"
		return "void"


# unary expressions invariants:
# -x<int|float> -> typeof(x)
# +x<int|float> -> typeof(x)
# !x -> bool
# ~x -> bool

@dataclass
class UnaryExpression_Node(Expression_Node):
	operator: str
	operand: Expression_Node

	def __repr__(self) -> str:
		return self.operator + self.operand.__repr__()
	def typename(self, **context: dict[str, Any]) -> str:
		if self.operator in ["~", "!"]:
			return "bool"
		return self.operand.typename(**context)







@dataclass
class BinaryExpression_Node(Expression_Node):
	operator: str
	left: Expression_Node
	right: Expression_Node

	def __repr__(self) -> str:
		return f"({self.left} {self.operator} {self.right})" 

	def typename(self, **context: dict[str, Any]) -> str:
		left_type: str = self.left.typename(**context)
		right_type: str = self.right.typename(**context)
		# assignment
		# x<int|float> += y<int|float> -> typeof(x)
		# x<int|float> -= y<int|float> -> typeof(x)
		# x<int|float> *= y<int|float> -> typeof(x)
		# x<int|float> /= y<int|float> -> typeof(x)
		# x<int|float> %= y<int|float> -> typeof(x)
		if self.operator in ["+=", "-=", "*=", "/=", "%="]:
			
			if self.left not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64 or f64")
			
			if self.right not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64 or f64")

			if self.left != self.right:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, right operand was of type {right_type}, expected both operands to be the same type")

			return left_type

		# logical operators
		# x<int|float> || y<int|float> -> bool
		# x<int|float> && y<int|float> -> bool
		elif self.operator in ["||", "&&"]:
			if self.left not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64 or f64")
			
			if self.right not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64 or f64")

			if self.left != self.right:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, right operand was of type {right_type}, expected both operands to be the same type")

			return "bool"

		# x<int|float> = y<int|float> -> void
		elif self.operator == "=":
			if self.left not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64 or f64")
			
			if self.right not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64 or f64")

			if self.left != self.right:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, right operand was of type {right_type}, expected both operands to be the same type")

			return "void"

		# bitwise operators
		# x<int> | y<int> -> int
		# x<int> ^ y<int> -> int
		# x<int> & y<int> -> int
		elif self.operator in ["|", "^", "&"]:
			if self.left != "i64":
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64")
			
			if self.right != "i64":
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64")

			return "i64"

		# comparisons
		# x<int|float|bool> == y<int|float|bool> -> bool
		# x<int|float|bool> != y<int|float|bool> -> bool
		# x<int|float|bool> <= y<int|float|bool> -> bool
		# x<int|float|bool> < y<int|float|bool> -> bool
		# x<int|float|bool> >= y<int|float|bool> -> bool
		# x<int|float|bool> > y<int|float|bool> -> bool
		elif self.operator in ["==", "!=", "<=", "<", ">=", ">"]:
			if self.left not in ["i64", "f64", "bool"]:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64, f64, or bool")
			
			if self.right not in ["i64", "f64", "bool"]:
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64, f64, or bool")

			if self.left != self.right:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, right operand was of type {right_type}, expected both operands to be the same type")

			return "bool"

		# shifts
		# x<int> << y<int>
		# x<int> << y<int>
		elif self.operator in ["<<", ">>"]:
			if self.left != "i64":
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64")
			
			if self.right != "i64":
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64")

			return "i64"

		# arithmetic
		# x<int|float> + y<int|float> -> typeof(x)
		# x<int|float> - y<int|float> -> typeof(x)
		# x<int|float> * y<int|float> -> typeof(x)
		# x<int|float> / y<int|float> -> typeof(x)
		# x<int|float> % y<int|float> -> typeof(x)
		elif self.operator in ["+", "-", "*", "/", "%"]:
			if self.left not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, expected i64 or f64")
			
			if self.right not in ["i64", "f64"]:
				raise SemanticError(f"operator `{self.operator}`: right operand was of type {right_type}, expected i64 or f64")

			if self.left != self.right:
				raise SemanticError(f"operator `{self.operator}`: left operand was of type {left_type}, right operand was of type {right_type}, expected both operands to be the same type")

			return left_type

		else:
			raise SemanticError(f"Unsupported binary operator `{self.operator}`")



@dataclass
class AssignExpression_Node(Expression_Node):
	operator: str				 # "=", "+=", ...
	target: Expression_Node #Rvalue
	value: Expression_Node #Lvalue
	
	def pretty(self) -> str:
		return repr(self.target) + self.operator + repr(self.value)

	def typename(self, **context: dict[str, Any]) -> str:
		if self.operator == "=":
			return "void"
		else:
			return self.target.typename(**context)

@dataclass
class MemberAccess_Node(Expression_Node):
	target: Expression_Node
	member: str

	def __repr__(self) -> str:

		if isinstance(self.target, MemberAccess_Node):
			return f"{self.target}.{self.member}"
		elif isinstance(self.target, VarRef_Node):
			return f"{self.target.name}.{self.member}"
		elif isinstance(self.target, FuncCall_Node):
			return f"{self.target.callee}"
		else:
			return "BadMemberAccess"
		assert False
		return ""

	def typename(self, **context: dict[str, Any]) -> str:
		assert "current_scope" in context, "MemberAccess_Node::typename expected current_scope as a keyword argument"
		current_scope = context["current_scope"]

		
		assert isinstance(current_scope, Scope_Node), "MemberAccess_Node::typename expected current_scope keyword argument to be a Scope_Node"

		# first, find the symbol's typename
		typename = self.target.typename(current_scope=current_scope)

		# if the typename is "void", then it can't have members
		if typename == "void":
			raise SemanticError("Attempted to access member of an undefined type")

		# validate the typename
		if not isinstance(typename, str):
			raise SemanticError("Invalid typename: typename was not a string")

		return f"{typename}.{self.member}"

@dataclass
class IndexExpression_Node(Expression_Node):
	target: Expression_Node # array
	index: Expression_Node # array index

	def typename(self, **context: dict[str, Any]) -> str:
		assert "current_scope" in context, "IndexExpression_Node::typename expected current_scope as a keyword argument"
		current_scope = context["current_scope"]

		
		assert isinstance(current_scope, Scope_Node), "IndexExpression_Node::typename expected current_scope keyword argument to be a Scope_Node"

		# first, find the target's typename
		typename = self.target.typename(current_scope=current_scope)

		# if the typename is "void", then it can't be indexed
		if typename == "void":
			raise SemanticError("Attempted to index an undefined type")

		# validate the typename
		if not isinstance(typename, str):
			raise SemanticError("Invalid typename: typename was not a string")
		# T[i] = T
		return f"{typename}"

@dataclass
class ArgumentList_Node(AST_Node):
	args: list[Expression_Node] = field(default_factory=list)


@dataclass
class FuncCall_Node(Expression_Node):
	callee: VarRef_Node # we restrict to VarRef_Node for now, but could be any expression in the future
	args: ArgumentList_Node = field(default_factory=ArgumentList_Node)

	def typename(self, **context: dict[str, Any]) -> str:
		# functable parameter validation
		assert "func_table" in context, "FuncCall_Node::typename expected func_table as a keyword argument"
		functions = context["func_table"]
		assert isinstance(functions, FunctionTable), "FuncCall_Node::typename expected func_table keyword argument to be a FunctionTable"

		# scope parameter validation
		assert "current_scope" in context, "FuncCall_Node::typename expected current_scope as a keyword argument"
		current_scope = context["current_scope"]
		assert isinstance(current_scope, Scope_Node), "FuncCall_Node::typename expected current_scope keyword argument to be a Scope_Node"

		# get the signature

		# function signature is callee's typename + arg types
		function_name = self.callee.name

		# there's no way to get the return type of a function call without knowing the function signature.
		signature = f"{function_name}({', '.join(arg.typename(current_scope=current_scope) for arg in self.args.args)})"

		# look up the function signature in the current scope
		return functions.get(signature, "void")



# ============================================================
# Statements
# ============================================================
@dataclass
class Initializer_Node(AST_Node):
	expression: Expression_Node

	def pretty(self) -> str:
		if self.expression is None:
			return "?"
		elif isinstance(self.expression, Literal_Node):
			return self.expression.pretty()
		else:
			return self.expression.__repr__()

	

@dataclass
class Declaration_Node(Statement_Node, TopLevel_Node):	  # legal in blocks and at file scope
	type: Type_Node
	id: str
	initializer: Initializer_Node | None = None

	def pretty(self) -> str:
		if self.initializer:
			return f"{self.type.pretty()} {self.id} = {self.initializer.pretty()}"
		return f"{self.type.pretty()} {self.id}"
		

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
	locals: Scope_Node | None = None # forwarding link; non-owning reference to the scope of the body block, for semantic analysis



@dataclass
class ForInitializer_Node(AST_Node):
	init: Expression_Node

@dataclass
class ForConditional_Node(AST_Node):
	cond: Expression_Node

@dataclass
class ForStep_Node(AST_Node):
	step: Statement_Node

@dataclass
class ForStatement_Node(Statement_Node):
	init: ForInitializer_Node
	condition: ForConditional_Node
	step: ForStep_Node
	body: StatementBlock_Node


@dataclass
class ReturnStatement_Node(Statement_Node):
	value: Expression_Node | None = None


# ============================================================
# Decorators
# ============================================================
@dataclass # delete maybe
class DecoratorType_Node(AST_Node):
	name: str

@dataclass 
class DecoratorValue_Node(AST_Node):	  # @export qsh
	value: str

@dataclass
class Decorator_Node(AST_Node):
	type: str
	args: ArgumentList_Node | DecoratorValue_Node | None = None

	def pretty(self) -> str:
		if isinstance(self.args, DecoratorValue_Node):
			return f"@{self.type} {self.args.value}"
		return f"@{self.type}(...)"

	def __repr__(self) -> str:
		return f"@{self.type}" 


@dataclass
class DecoratorList(AST_Node):
	decorators: list[Decorator_Node]


# ============================================================
# Top-level definitions
# ============================================================
@dataclass
class Parameter_Node(AST_Node):
	type: Type_Node
	name: Identifier_Node

	def pretty(self) -> str:
		return f"{self.type.pretty()} {self.name.name}"

@dataclass
class ParameterList_Node(AST_Node):
	parameters: list[Parameter_Node]

	def pretty(self) -> str:
		result = '('
		for param in self.parameters:
			result += f"{param.type.pretty()} {param.name.name}, "

		return result + ')'



@dataclass
class FunctionDefinition_Node(TopLevel_Node):
	return_type: Type_Node
	name: Identifier_Node
	parameters: list[Parameter_Node]
	body: StatementBlock_Node
	decorators: list[Decorator_Node] = field(default_factory=list)


	


@dataclass
class StructMember_Node(AST_Node):
	type: Type_Node
	id: Identifier_Node
	initializer: Initializer_Node | None = None

	def pretty(self) -> str:
		return f"{self.type.pretty()} {self.id} = {self.initializer.pretty() if self.initializer is not None else "?"}"

@dataclass
class StructDefinition(TopLevel_Node):
	name: Identifier_Node
	members: list[StructMember_Node]
	virtual: bool = False
	decorators: list[Decorator_Node] = field(default_factory=list)

	def to_ir(self, types: TypeTable) -> ir.LiteralStructType:
		# convert the struct definition to an LLVM IR type
		member_types = [types[member.type.typename] for member in self.members]
		return ir.LiteralStructType(member_types)

	

		

@dataclass
class Program_Node(AST_Node):
	entries: list[TopLevel_Node] = field(default_factory=list)
	globals: Scope_Node | None = None

	def children(self) -> list[TopLevel_Node]:
		return self.entries



@dataclass
class Scope_Node:
	variables: SymbolTable
	# doesn't have to be unique or set or useful, just for debugging
	debug_name: str
	parent: Scope_Node | None

	def pretty(self) -> str:
		result = f" {self.debug_name}{str(self.variables)}"
		if self.parent is not None:
			result += " -> " + self.parent.pretty()
		return result

	def find_recursive(self, key: str) -> str:
		# Prefer locals over globals
		if find := self.find(key):
			return find
		if self.parent is not None:
			return self.parent.find_recursive(key)

	def find(self, key: str) -> str:
		if key in self.variables:
			return self.variables[key]
		
		return "void"



# Non-tokens

# Local-scope
class SymbolTable(dict[str, str]):
	""" Maps Identifier_Node -> typename, scope-local """
	pass

