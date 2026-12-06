"""
	Defines AST Nodes for Entity Query Language
"""
from dataclasses import dataclass, field, replace
from abc import abstractmethod
from type_rules import common_type, is_convertible_to
from llvmlite import ir
from type_rules import *
from typing import Any
from type_rules import TypeTable, is_numeric, is_float, is_int
from utilities import SemanticError


# Non-tokens

# Local-scope
class SymbolTable(dict[str, str]):
	""" Maps Identifier_Node -> typename, scope-local """
	
	pass




# ============================================================
# Roots
# ============================================================
@dataclass
class AST_Node:
	# kw_only so subclasses can still have required fields
	line: int | None = field(default=None, kw_only=True, repr=False)
	column: int | None = field(default=None, kw_only=True, repr=False)



class Expression_Node(AST_Node):
	"""Anything that evaluates to a value."""
	
	@abstractmethod
	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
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
# NOTE: Only ever used in declarations and struct members!
@dataclass
class Identifier_Node(AST_Node):		  # a name being *declared*
	name: str

	#def pretty(self) -> str:
	#	return f'ID "{self.name}"'

	



@dataclass
class VarRef_Node(Expression_Node):		# a name being *used*
	name: str

	#def pretty(self) -> str:
#	return f'Ref "{self.name}"'

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		
		t = current_scope.find_recursive(self.name)
		if t is None:
			raise SemanticError(f"undefined symbol `{self.name}`")
		return t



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


	#def pretty(self) -> str:
	#	qualifiers = [
	#		name for name in ("static", "inline", "mut", "const")
	#		if getattr(self, name)
	#	]
	#
	#	result = " ".join(qualifiers + [self.typename or "???"])

	#	if self.array_size is not None:
	#		result += f"[{self.array_size}]"
	#
	#	if self.reference:
	#		result += "&"
	#
	#	return result

	#def __repr__(self) -> str:
	#	return self.pretty()
	
	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		assert isinstance(type_table, TypeTable), "type_table was not a TypeTable"

		base_type = type_table[self.typename]

		if base_type is ir.VoidType():
			return ir.VoidType()

		if isinstance(self.array_size, int):
			return ir.ArrayType(base_type, self.array_size)

		if self.reference:
			return ir.ArrayType(base_type, self.array_size)

		return base_type

from dataclasses import dataclass
from dataclasses import field


			


# ============================================================
# Expressions
# ============================================================
@dataclass
class Literal_Node(Expression_Node):
	value: str | int | float | bool

	#def pretty(self) -> str:
	#	if isinstance(self.value, int):
	#		return f"{self.value}"
	#	elif isinstance(self.value, float):
	#		return f"{self.value}f"
	#	elif isinstance(self.value, str):
	#		return f'"{self.value}"'
	#	elif isinstance(self.value, bool):
	#		if self.value:
	#			return "true"
	#		return "false"
	#	assert False, "Literal_Node expression has illegal primitive type"
	#	return "<invalid literal type>"

	#def __repr__(self, **ctx: dict[str, Any]) -> str:
#		return self.pretty()


	

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		# bool must be checked before int: isinstance(True, int) is True
		if isinstance(self.value, bool):
			return ir.IntType(1)
		if isinstance(self.value, int):
			t = smallest_int_type(self.value)
			if t is None:
				raise SemanticError(f"integer literal {self.value} does not fit in 64 bits")
			return t
		if isinstance(self.value, float):
			return ir.FloatType()
		if isinstance(self.value, str):
			return ir.ArrayType(ir.IntType(8), len(self.value) + 1) # Need one more for the null terminator
		return ir.VoidType()




@dataclass
class UnaryExpression_Node(Expression_Node):
	operator: str
	operand: Expression_Node

	#def __repr__(self) -> str:
	#	return self.operator + self.operand.__repr__()
	

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		if self.operator in ("~", "!"):
			return ir.IntType(1)
		return self.operand.ir_type(func_table, current_scope, type_table)







@dataclass
class BinaryExpression_Node(Expression_Node):
	operator: str
	left: Expression_Node
	right: Expression_Node

	#def __repr__(self) -> str:
	#	return f"({self.left} {self.operator} {self.right})" 

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		lt = self.left.ir_type(func_table, current_scope, type_table)
		rt = self.right.ir_type(func_table, current_scope, type_table)
		op = self.operator

		def fail(msg: str):
			raise SemanticError(f"operator `{op}`: {msg}")

		def both(pred, what: str):
			if not pred(lt): fail(f"left operand was of type {lt}, expected {what}")
			if not pred(rt): fail(f"right operand was of type {rt}, expected {what}")

		if op == "=":
			if not is_convertible_to(rt, lt): fail(f"{rt} is not convertible to {lt}")
			return ir.VoidType()

		if op in ("+=", "-=", "*=", "/=", "%="):
			both(is_numeric, "integer or float")
			if not is_convertible_to(rt, lt): fail(f"{rt} is not convertible to {lt}")
			return lt								   # compound assignment never widens the target

		if op in ("||", "&&"):
			both(is_truthy, "bool or integer")
			return ir.IntType(1)

		if op in ("<<", ">>"):
			both(is_int, "integer")
			return lt								   # shifts keep the left operand's type

		if op in ("|", "^", "&"):
			both(is_int, "integer")
			return common_type(lt, rt)

		if op in ("==", "!=", "<=", "<", ">=", ">"):
			both(lambda t: is_numeric(t) or is_bool(t), "integer, float, or bool")
			return ir.IntType(1)								 # operands are promoted to common_type, result is bool

		if op in ("+", "-", "*", "/", "%"):
			both(is_numeric, "integer or float")
			return common_type(lt, rt)

		fail("unsupported operator")

@dataclass
class CastExpression_Node(Expression_Node):
	new_type: str
	target: Expression_Node

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		if self.new_type in type_table:
			return type_table[self.new_type]
		return ir.VoidType()
	


@dataclass
class AssignExpression_Node(Expression_Node):
	operator: str				 # "=", "+=", ...
	target: Expression_Node #Rvalue
	value: Expression_Node #Lvalue
	
	#def pretty(self) -> str:
	#	return repr(self.target) + self.operator + repr(self.value)

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		return ir.VoidType() if self.operator == "=" else self.target.ir_type(func_table, current_scope, type_table)

@dataclass
class MemberAccess_Node(Expression_Node):
	target: Expression_Node
	member: str

	"""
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

	"""

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		t = self.target.ir_type(func_table, current_scope, type_table)
		if isinstance(t, ir.PointerType):	  # auto-deref references
			t = t.pointee
		if not isinstance(t, dict):
			raise SemanticError(f"type {t} has no members")
		return type_table.member_type("vec3",t, self.member)   # raises SemanticError if absent

@dataclass
class IndexExpression_Node(Expression_Node):
	target: Expression_Node # array
	index: Expression_Node # array index

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:
		t = self.target.ir_type(func_table, current_scope, type_table)
		if isinstance(t, ir.ArrayType):
			return t.element
		if isinstance(t, ir.PointerType):
			return t.pointee
		raise SemanticError(f"type {t} cannot be indexed")

@dataclass
class ArgumentList_Node(AST_Node):
	args: list[Expression_Node] = field(default_factory=list)

a = {}

def ir_type_to_string(T: ir.Type | dict) -> str:
	match True:
		case _ if isinstance(T, dict):
			print(T)
			raise NotImplementedError("ir_type_to_string(dict) isn't supported")

		case _ if T == ir.IntType(1):
			return "bool"

		case _ if isinstance(T, ir.IntType):
			return f"i{T.width}"

		case _ if isinstance(T, ir.FloatType):
			return "f32"

		case _ if isinstance(T, ir.DoubleType):
			return "f64"

		case _ if isinstance(T, ir.VoidType):
			return "void"

		case _ if isinstance(T, ir.PointerType):
			return f"{ir_type_to_string(T.pointee)}*"

		case _ if isinstance(T, ir.ArrayType):
			return f"[{T.count} x {ir_type_to_string(T.element)}]"

		case _ if isinstance(T, ir.LiteralStructType):
			members = [ir_type_to_string(member) for member in T.elements]
			return "{" + ", ".join(members) + "}"

		case _:
			raise TypeError(f"Unsupported LLVM type: {type(T).__name__}")

@dataclass
class FuncCall_Node(Expression_Node):
	callee: str # we restrict to VarRef_Node for now, but could be any expression in the future
	args: ArgumentList_Node = field(default_factory=ArgumentList_Node)

	def signature(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> str:
		arg_Ts = [ir_type_to_string(arg.ir_type(None, None, type_table)) for arg in self.args.args]
		sig = f"{self.callee}({str(*arg_Ts)})"
		print("sig:",sig)
		return sig

	def ir_type(self, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ir.Type:

		
		# Construct this function's signature
		#placeholder
		signature = self.signature(func_table, current_scope, type_table)
		print(f"signature: {signature}")
		print("func_table: ",func_table.items())
		print()
		print()

		# look up the function
		fn = func_table.resolve(signature)

		# get its return type
		return fn.return_t
		

		# picks the cheapest overload the arguments convert to; raises SemanticError
		# if the name is undefined, nothing matches, or the call is ambiguous
		#

		#self.resolved = fn
		#return fn.ftype.return_type


# ============================================================
# Statements
# ============================================================
@dataclass
class Initializer_Node(AST_Node):
	expression: Expression_Node

	#def pretty(self) -> str:
	#	if self.expression is None:
	#		return "?"
	#	elif isinstance(self.expression, Literal_Node):
	#		return self.expression.pretty()
	#	else:
	#		return self.expression.__repr__()

	

@dataclass
class DeclarationStatement_Node(Statement_Node, TopLevel_Node):	  # legal in blocks and at file scope
	type: Type_Node
	id: str
	initializer: Initializer_Node | None = None

	#def pretty(self) -> str:
	#	if self.initializer:
	#		return f"{self.type.pretty()} {self.id} = {self.initializer.pretty()}"
	#	return f"{self.type.pretty()} {self.id}"
		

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

	#def pretty(self) -> str:
	#	if isinstance(self.args, DecoratorValue_Node):
	#		return f"@{self.type} {self.args.value}"
	#	return f"@{self.type}(...)"

	#def __repr__(self) -> str:
	#	return f"@{self.type}" 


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

	#def pretty(self) -> str:
	#	return f"{self.type.pretty()} {self.name.name}"

@dataclass
class ParameterList_Node(AST_Node):
	parameters: list[Parameter_Node]

	#def pretty(self) -> str:
	#	result = '('
	#	for param in self.parameters:
	#		result += f"{param.type.pretty()} {param.name.name}, "

	#	return result + ')'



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

	def to_structure(self, types: TypeTable) -> dict[str, ir.Type | dict[str, ir.Type]]:
		
		result = {}
		i = 0

		for member in self.members:

			member_t = types.qualified_ir_type(member.type)

			initializer = None

			if member.initializer is not None:
				initializer = member.initializer.expression

			result[member.id] = (i, member_t, initializer)

			i = i + 1

		return result
			

	

		

@dataclass
class Program_Node(AST_Node):
	entries: list[TopLevel_Node] = field(default_factory=list)
	globals: Scope_Node | None = None

	def children(self) -> list[TopLevel_Node]:
		return self.entries



#@dataclass
class Scope_Node:
	variables: SymbolTable
	# doesn't have to be unique or set or useful, just for debugging
	debug_name: str
	parent: Scope_Node | None

	#def pretty(self) -> str:
	#	result = f" {self.debug_name}{str(self.variables)}"
	#	if self.parent is not None:
	#		result += " -> " + self.parent.pretty()
	#	return result

	def find(self, key: str) -> ir.Type | None:
		return self.variables.get(key)

	def find_recursive(self, key: str) -> ir.Type | None:
		if (t := self.find(key)) is not None:
			return t
		return self.parent.find_recursive(key) if self.parent else None

	def __init__(self, name: str, parent: Scope_Node):
		self.variables = SymbolTable()
		self.debug_name = name
		self.parent = parent

	def to_dict(self):

		return {self.debug_name: {

			"variables": [(k, v) for k, v in self.variables.items()],
			"parent": self.parent.to_dict() if self.parent is not None else "<empty>"

		}}





