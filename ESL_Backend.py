
from abc import ABC, abstractmethod
from contextlib import contextmanager

from ESL_AST_Nodes import *
from lark import Tree

class ESLBackend(ABC):
	"""
	Common AST traversal interface for ESL execution backends.

	Concrete backends provide the semantics of individual AST nodes.
	This class provides the traversal and dispatch structure.
	"""

	program: Tree
	type_table: ResolvedTypeTable
	functions: FunctionTable

	def __init__(self, program: Tree, type_table: ResolvedTypeTable, functions: FunctionTable | dict):
		self.program = program
		self.type_table = type_table
		self.functions = functions

	# ---------------------------------------------------------
	# Scope management
	# ---------------------------------------------------------

	# Returns a scope
	@abstractmethod
	def enter_scope(self):
		raise NotImplementedError

	# Frees a scope
	@abstractmethod
	def leave_scope(self, scope) -> None:
		raise NotImplementedError


	# ---------------------------------------------------------
	# Statement traversal
	# ---------------------------------------------------------

	def visit_statement(self, node: Statement_Node):
		match node:
			case ExpressionStatement_Node():
				return self.visit_expression(node.expression)

			case Declaration_Node():
				return self.visit_declaration(node)

			case IfStatement_Node():
				return self.visit_if_statement(node)

			case ForStatement_Node():
				return self.visit_for_statement(node)

			case WhileStatement_Node():
				return self.visit_while_statement(node)

			case StatementBlock_Node():
				return self.visit_statement_block(node)

			case ReturnStatement_Node():
				return self.visit_return_statement(node)

			case _:
				raise NotImplementedError(
					f"Unsupported statement node: {type(node).__name__}"
				)

	def visit_statement_block(self, node: StatementBlock_Node):
		"""
		Visit a block in a new lexical scope.
		"""
		scope = self.enter_scope()
		try:
			for statement in node.statements:
				self.visit_statement(statement)
		finally:
			self.leave_scope(scope)

	# ---------------------------------------------------------
	# Expression traversal
	# ---------------------------------------------------------

	def visit_expression(self, node: Expression_Node):
		match node:
			case int() | float() | str() | bool():
				return self.visit_literal(node)

			case VarRef_Node():
				return self.visit_variable(node)

			case MemberAccess_Node():
				return self.visit_member_access(node)

			case IndexExpression_Node():
				return self.visit_index_expression(node)

			case UnaryExpression_Node():
				return self.visit_unary_expression(node)

			case BinaryExpression_Node():
				return self.visit_binary_expression(node)

			case AssignExpression_Node():
				return self.visit_assignment(node)

			case FuncCall_Node():
				return self.visit_function_call(node)

			case CastExpression_Node():
				return self.visit_cast(node)

			case _:
				raise NotImplementedError(
					f"Unsupported expression node: {type(node).__name__}"
				)

	# ---------------------------------------------------------
	# Expression backend hooks
	# ---------------------------------------------------------

	@abstractmethod
	def visit_literal(self, node):
		raise NotImplementedError

	@abstractmethod
	def visit_variable(self, node: VarRef_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_member_access(self, node: MemberAccess_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_index_expression(self, node: IndexExpression_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_unary_expression(self, node: UnaryExpression_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_binary_expression(self, node: BinaryExpression_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_assignment(self, node: AssignExpression_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_function_call(self, node: FuncCall_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_cast(self, node: CastExpression_Node):
		raise NotImplementedError

	# ---------------------------------------------------------
	# Statement backend hooks
	# ---------------------------------------------------------

	@abstractmethod
	def visit_declaration(self, node: Declaration_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_if_statement(self, node: IfStatement_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_for_statement(self, node: ForStatement_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_while_statement(self, node: WhileStatement_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_return_statement(self, node: ReturnStatement_Node):
		raise NotImplementedError

	@abstractmethod
	def visit_function_definition_node(self, node: FunctionDefinition_Node) -> None:
		raise NotImplementedError
