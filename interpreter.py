
from __future__ import annotations

import ctypes
import operator

from dataclasses import dataclass
from typing import Callable

from ast_nodes import *
from ir_types import (
	Type_t,
	ArrayType,
	ResolvedTypeTable,
	i32_t,
	f64_t,
	bool_t,
	u8_t,
	void_t,
)
from type_rules import (
	NativeFunction,
	FunctionTable,
	primitive_types,
)
from config import *
from ESLTranslator import *
from semantic_analysis import *
from frontend import create_parser

# ------------------------------------------------------
# RUNTIME VALUES
# ------------------------------------------------------

CType = type
CTypeInstance = object


@dataclass
class ReturnSignal(Exception):
	value: CTypeInstance | None


def ctypes_class_instance_ctor(
	T: CType,
	initial_value=None,
) -> CTypeInstance:
	"""Construct a ctypes value, copying existing values when necessary."""

	if initial_value is None:
		return T()

	if isinstance(initial_value, T):
		# ctypes aggregates are mutable. Copy instead of sharing storage.
		if issubclass(T, (ctypes.Structure, ctypes.Union, ctypes.Array)):
			result = T()
			ctypes.memmove(
				ctypes.addressof(result),
				ctypes.addressof(initial_value),
				ctypes.sizeof(T),
			)
			return result

		return T(initial_value.value) if isinstance(
			initial_value, ctypes._SimpleCData
		) else T(initial_value)

	if isinstance(initial_value, ctypes._SimpleCData):
		initial_value = initial_value.value

	if isinstance(initial_value, dict):
		return T(**initial_value)

	if isinstance(initial_value, (tuple, list)):
		return T(*initial_value)

	return T(initial_value)


def scalar_value(value: CTypeInstance):
	"""Extract the Python scalar from a ctypes scalar."""

	if isinstance(value, ctypes._SimpleCData):
		return value.value

	raise TypeError(
		f"{type(value).__name__} is not a scalar ctypes value"
	)


def truthy(value: CTypeInstance) -> bool:
	if isinstance(value, ctypes._SimpleCData):
		return bool(value.value)

	raise TypeError(
		f"{type(value).__name__} does not have ESL truthiness"
	)


def identifier_name(identifier) -> str:
	"""Accept either an Identifier_Node or an already-normalized name."""

	if isinstance(identifier, Identifier_Node):
		return identifier.name

	if isinstance(identifier, str):
		return identifier

	raise TypeError(
		f"Expected identifier or str, got {type(identifier).__name__}"
	)


@dataclass
class LValue:
	"""
	A reference to a writable storage location.

	Reading an lvalue produces its current value. Writing it updates the
	original storage location rather than a temporary copy.
	"""

	load: Callable[[], CTypeInstance]
	store: Callable[[CTypeInstance], None]

	def get(self) -> CTypeInstance:
		return self.load()

	def set(self, value: CTypeInstance) -> None:
		self.store(value)


# ------------------------------------------------------
# TYPE REGISTRY
# ------------------------------------------------------

class LiveTypeTable:
	"""Maps semantic type names to their corresponding ctypes classes."""

	def __init__(self):
		self.types: dict[str, CType] = {}

	def get(self, name: str) -> CType:
		try:
			return self.types[name]
		except KeyError:
			raise KeyError(
				f"Runtime type `{name}` was not registered"
			) from None

	def set(self, name: str, T: CType) -> None:
		self.types[name] = T

	def add_semantic_types(
		self,
		types: dict[str, Type_t],
	) -> None:
		for name, semantic_type in types.items():
			self.set(name, semantic_type.to_ctypes())


# ------------------------------------------------------
# STACK
# ------------------------------------------------------

class StackFrame:
	"""A lexical scope containing allocated runtime objects."""

	def __init__(self, parent: StackFrame | None = None):
		self.parent = parent
		self.locals: dict[str, CTypeInstance] = {}

	def push_frame(self) -> StackFrame:
		return StackFrame(self)

	def pop_frame(self) -> StackFrame:
		if self.parent is None:
			raise RuntimeError("Cannot pop the root stack frame")

		return self.parent

	def find_frame(self, name: str) -> StackFrame:
		if name in self.locals:
			return self

		if self.parent is not None:
			return self.parent.find_frame(name)

		raise NameError(f"Undefined variable: {name}")

	def get(self, name: str) -> CTypeInstance:
		frame = self.find_frame(name)
		return frame.locals[name]

	def set(self, name: str, value: CTypeInstance) -> None:
		frame = self.find_frame(name)
		current = frame.locals[name]

		frame.locals[name] = ctypes_class_instance_ctor(
			type(current),
			value,
		)

	def declare(self, name: str, value: CTypeInstance) -> None:
		if name in self.locals:
			raise RuntimeError(
				f"Variable already declared: {name}"
			)

		self.locals[name] = value

	def alloca(
		self,
		name: str,
		T: CType,
		initial_value=None,
	) -> CTypeInstance:
		if name in self.locals:
			raise RuntimeError(
				f"Symbol `{name}` already exists in this scope"
			)

		instance = ctypes_class_instance_ctor(T, initial_value)
		self.locals[name] = instance
		return instance

	def dump(self) -> None:
		frame = self
		count = 0

		while frame is not None:
			if frame.locals:
				if count != 0:
					print("-" * 77)

				for name, instance in frame.locals.items():
					if isinstance(instance, ctypes._SimpleCData):
						value = instance.value
					else:
						value = repr(instance)

					indent = "  " * count
					print(
						f"{indent}{name}: "
						f"{type(instance).__name__} = {value}"
					)

			frame = frame.parent
			count += 1

		print("-" * 77)


# ------------------------------------------------------
# INTERPRETER
# ------------------------------------------------------

class ESLInterpreterContext:
	"""
	Tree-walking ESL interpreter.

	Semantic types are Type_t instances. Runtime storage is represented
	by ctypes classes and instances.
	"""

	def __init__(
		self,
		program,
		type_table: ResolvedTypeTable,
		builtin_functions: FunctionTable | None = None,
	):
		self.program = program
		self.type_table = type_table

		self.live_type_table = LiveTypeTable()
		self.live_type_table.add_semantic_types(primitive_types)

		self.stack = StackFrame()

		self.functions: FunctionTable = (
			builtin_functions
			if builtin_functions is not None
			else FunctionTable()
		)

		# Keep user definitions separately from native overloads.
		self.user_functions: dict[str, FunctionDefinition_Node] = {}

		self.prepare_for_execution()

	# --------------------------------------------------
	# TYPE CONVERSION

	def runtime_type(self, semantic_type: Type_t) -> CType:
		assert isinstance(
			semantic_type, Type_t
		), (
			f"Expected Type_t, got {type(semantic_type).__name__}"
		)

		# Prefer registered runtime types. This matters for user structs.
		for name, candidate in self.type_table.types.items():
			if candidate is semantic_type:
				try:
					return self.live_type_table.get(name)
				except KeyError:
					break

		return semantic_type.to_ctypes()

	def coerce_runtime_value(
		self,
		value: CTypeInstance,
		destination: Type_t,
	) -> CTypeInstance:
		"""Convert a runtime value to its destination ctypes type."""

		return ctypes_class_instance_ctor(
			self.runtime_type(destination),
			value,
		)

	def infer_literal_type(self, value: object) -> Type_t:
		"""
		Infer the runtime type for an unannotated literal.

		This follows the current interpreter convention:
		int -> i32, float -> f64, bool -> bool, str -> byte array.
		"""

		if type(value) is bool:
			return bool_t

		if type(value) is int:
			return i32_t

		if type(value) is float:
			return f64_t

		if type(value) is str:
			encoded = value.encode("utf-8") + b"\0"
			return ArrayType(u8_t, len(encoded))

		raise TypeError(
			f"Unsupported literal type: {type(value).__name__}"
		)

	# --------------------------------------------------
	# SETUP

	def register_native_function(
		self,
		function: NativeFunction,
	) -> None:
		self.functions.register_native_function(function)

	def register_structure(self, node: StructDefinition) -> None:
		semantic_members = node.to_structure(self.type_table)

		fields = [
			(name, self.runtime_type(member_type))
			for name, (index, member_type, initializer)
			in semantic_members.items()
		]

		def __repr__(instance) -> str:
			members = [
				f"{member_name} = {getattr(instance, member_name)!r}"
				for member_name, *_ in instance._fields_
			]

			return (
				f"struct {type(instance).__name__} "
				f"{{ {', '.join(members)} }}"
			)

		runtime_type = type(
			node.name.name,
			(ctypes.Structure,),
			{
				"_fields_": fields,
				"__repr__": __repr__,
			},
		)

		self.live_type_table.set(
			node.name.name,
			runtime_type,
		)

	def prepare_for_execution(self) -> None:
		structures = [
			entry
			for entry in self.program.entries
			if isinstance(entry, StructDefinition)
		]

		functions = [
			entry
			for entry in self.program.entries
			if isinstance(entry, FunctionDefinition_Node)
		]

		globals_ = [
			entry
			for entry in self.program.entries
			if isinstance(entry, Declaration_Node)
		]

		# Register all structures before allocating globals.
		for structure in structures:
			self.register_structure(structure)

		# Keep user function definitions available for calls and entry points.
		for function in functions:
			name = identifier_name(function.name)

			if name in self.user_functions:
				raise RuntimeError(
					f"Duplicate function definition: {name}"
				)

			self.user_functions[name] = function

		for declaration in globals_:
			self.interpret_declaration(declaration)

	def declared_runtime_type(self, node: Type_Node) -> CType:
		if isinstance(node, str):
			return self.live_type_table.get(node)
		return self.live_type_table.get(node.typename)

	# --------------------------------------------------
	# LVALUES

	def rvalue_cast(
		self,
		lvalue: LValue,
		rvalue: object,
	) -> CTypeInstance:
		return ctypes_class_instance_ctor(
			type(lvalue.get()),
			rvalue,
		)

	def eval_lvalue(self, node: Expression_Node) -> LValue:
		"""
		Resolve an expression to writable storage.

		This is intentionally separate from eval_rvalue. Expressions
		such as literals and function-call results are not writable.
		"""

		if isinstance(node, VarRef_Node):
			name = identifier_name(node.name)
			frame = self.stack.find_frame(name)

			def load():
				return frame.locals[name]

			def store(value):
				current = frame.locals[name]
				frame.locals[name] = ctypes_class_instance_ctor(
					type(current),
					value,
				)

			return LValue(load, store)

		if isinstance(node, MemberAccess_Node):
			parent = self.eval_lvalue(node.target)
			target = parent.get()

			if not isinstance(target, ctypes.Structure):
				raise TypeError(
					"Member access requires a structure, "
					f"got {type(target).__name__}"
				)

			member_name = identifier_name(node.member)

			fields = {
				name: field_type
				for name, field_type, *_ in target._fields_
			}

			if member_name not in fields:
				raise AttributeError(
					f"{type(target).__name__} has no member "
					f"`{member_name}`"
				)

			field_type = fields[member_name]

			def load_member():
				# ctypes returns Python scalars for simple fields.
				value = getattr(parent.get(), member_name)

				if issubclass(field_type, ctypes._SimpleCData):
					return field_type(value)

				return value

			def store_member(value):
				target_instance = parent.get()
				converted = ctypes_class_instance_ctor(
					field_type,
					value,
				)
				setattr(target_instance, member_name, converted)

			return LValue(load_member, store_member)

		if isinstance(node, IndexExpression_Node):
			parent = self.eval_lvalue(node.left)
			target = parent.get()

			index = scalar_value(self.eval_rvalue(node.index))

			if not isinstance(target, ctypes.Array):
				raise TypeError(
					"Indexing requires an array, "
					f"got {type(target).__name__}"
				)

			if not isinstance(index, int):
				raise TypeError("Array index must be an integer")

			if index < 0 or index >= len(target):
				raise IndexError(
					f"Array index {index} is out of bounds"
				)

			element_type = target._type_

			def load_element():
				current = parent.get()
				value = current[index]

				if issubclass(
					element_type,
					ctypes._SimpleCData,
				):
					return element_type(value)

				return value

			def store_element(value):
				current = parent.get()
				converted = ctypes_class_instance_ctor(
					element_type,
					value,
				)

				if isinstance(
					element_type,
					ctypes._SimpleCData,
				):
					current[index] = converted.value
				else:
					current[index] = converted

			return LValue(load_element, store_element)

		raise TypeError(
			f"{type(node).__name__} is not an assignable expression"
		)

	# --------------------------------------------------
	# RVALUES

	def eval_rvalue(self, node: Expression_Node) -> CTypeInstance:
		if isinstance(node, (int, float, str, bool)):
			semantic_type = self.infer_literal_type(node)
			return self.interpret_literal(node, semantic_type)

		if isinstance(node, VarRef_Node):
			return self.eval_lvalue(node).get()

		if isinstance(node, MemberAccess_Node):
			return self.eval_lvalue(node).get()

		if isinstance(node, IndexExpression_Node):
			return self.eval_lvalue(node).get()

		if isinstance(node, UnaryExpression_Node):
			return self.interpret_unary(node)

		if isinstance(node, BinaryExpression_Node):
			return self.interpret_binary(node)

		if isinstance(node, AssignExpression_Node):
			return self.interpret_assignment(node)

		if isinstance(node, FuncCall_Node):
			return self.interpret_function_call(node)
		if isinstance(node, CastExpression_Node):
			value = self.eval_rvalue(node.target)
			destination_type = self.type_table.get(node.new_type)
			return self.coerce_runtime_value(value, destination_type)


		raise NotImplementedError(
			f"Rvalue evaluation is not implemented for "
			f"{type(node).__name__}"
		)

	# Compatibility wrapper.
	def interpret_expression_node(self, node: Expression_Node):
		return self.eval_rvalue(node)

	# --------------------------------------------------
	# EXPRESSIONS

	def interpret_literal(
		self,
		value: object,
		semantic_type: Type_t,
	) -> CTypeInstance:
		runtime_type = self.runtime_type(semantic_type)

		if isinstance(value, str):
			encoded = value.encode("utf-8") + b"\0"
			return runtime_type(encoded)

		return runtime_type(value)

	def interpret_unary(self, node: UnaryExpression_Node):
		operand = self.eval_rvalue(node.operand)
		value = scalar_value(operand)

		match node.operator:
			case "+":
				return type(operand)(+value)

			case "-":
				return type(operand)(-value)

			case "!":
				return ctypes.c_bool(not truthy(operand))

			case "~":
				return type(operand)(~value)

			case _:
				raise RuntimeError(
					f"Unknown unary operator: {node.operator}"
				)

	def interpret_binary(self, node: BinaryExpression_Node):
		# Logical operators short-circuit, just like C.
		if node.operator == "&&":
			lhs = self.eval_rvalue(node.left)

			if not truthy(lhs):
				return ctypes.c_bool(False)

			return ctypes.c_bool(
				truthy(self.eval_rvalue(node.right))
			)

		if node.operator == "||":
			lhs = self.eval_rvalue(node.left)

			if truthy(lhs):
				return ctypes.c_bool(True)

			return ctypes.c_bool(
				truthy(self.eval_rvalue(node.right))
			)

		if node.operator == "=":
			target = self.eval_lvalue(node.left)
			value = self.eval_rvalue(node.right)

			target.set(value)
			return target.get()

		lhs = self.eval_rvalue(node.left)
		rhs = self.eval_rvalue(node.right)

		a = scalar_value(lhs)
		b = scalar_value(rhs)

		result_type = type(lhs)

		operations = {
			"+": operator.add,
			"-": operator.sub,
			"*": operator.mul,
			"/": operator.truediv,
			"%": operator.mod,
			"&": operator.and_,
			"|": operator.or_,
			"^": operator.xor,
			"<<": operator.lshift,
			">>": operator.rshift,
		}

		comparisons = {
			"==": operator.eq,
			"!=": operator.ne,
			"<": operator.lt,
			"<=": operator.le,
			">": operator.gt,
			">=": operator.ge,
		}

		if node.operator in comparisons:
			return ctypes.c_bool(
				comparisons[node.operator](a, b)
			)

		if node.operator in operations:
			result = operations[node.operator](a, b)

			# Integer division should produce an integer result.
			if (
				isinstance(lhs, ctypes._SimpleCData)
				and isinstance(a, int)
				and not isinstance(a, bool)
				and node.operator == "/"
			):
				result = int(result)

			return result_type(result)

		raise RuntimeError(
			f"Unknown binary operator: {node.operator}"
		)

	def interpret_assignment(
		self,
		node: AssignExpression_Node,
	):
		target = self.eval_lvalue(node.target)
		value = self.eval_rvalue(node.value)

		if node.operator == "=":
			target.set(value)
			return target.get()

		old_value = target.get()

		a = scalar_value(old_value)
		b = scalar_value(value)

		operations = {
			"+=": operator.add,
			"-=": operator.sub,
			"*=": operator.mul,
			"/=": operator.truediv,
			"%=": operator.mod,
			"&=": operator.and_,
			"|=": operator.or_,
			"^=": operator.xor,
			"<<=": operator.lshift,
			">>=": operator.rshift,
		}

		try:
			result = operations[node.operator](a, b)
		except KeyError:
			raise RuntimeError(
				f"Unknown assignment operator: {node.operator}"
			) from None

		if (
			isinstance(old_value, ctypes._SimpleCData)
			and isinstance(a, int)
			and not isinstance(a, bool)
			and node.operator == "/="
		):
			result = int(result)

		target.set(result)
		return target.get()

	# --------------------------------------------------
	# DECLARATIONS

	def interpret_declaration(self, node: Declaration_Node):
		name = identifier_name(node.id)
		semantic_type = self.type_table.get(node.type.typename)

		initial_value = None

		if (
			node.initializer is not None
			and node.initializer.expression is not None
		):
			initial_value = self.eval_rvalue(
				node.initializer.expression
			)

			initial_value = self.coerce_runtime_value(
				initial_value,
				semantic_type,
			)

		return self.stack.alloca(
			name,
			self.runtime_type(semantic_type),
			initial_value,
		)

	# --------------------------------------------------
	# STATEMENTS

	def interpret_statement(
		self,
		node: Statement_Node,
	) -> None:

		if isinstance(node, ExpressionStatement_Node):
			self.eval_rvalue(node.expression)
			return

		if isinstance(node, Declaration_Node):
			self.interpret_declaration(node)
			return

		if isinstance(node, IfStatement_Node):
			self.interpret_if_statement(node)
			return

		if isinstance(node, ForStatement_Node):
			self.interpret_for_statement(node)
			return

		if isinstance(node, WhileStatement_Node):
			self.interpret_while_statement(node)
			return

		if isinstance(node, StatementBlock_Node):
			self.interpret_statement_block(node)
			return

		if isinstance(node, ReturnStatement_Node):
			returned_value = (
				self.eval_rvalue(node.value)
				if node.value is not None
				else None
			)

			raise ReturnSignal(returned_value)

		

		

		raise NotImplementedError(
			f"Statement evaluation is not implemented for "
			f"{type(node).__name__}"
		)

	def interpret_statement_block(
		self,
		node: StatementBlock_Node,
	) -> None:
		previous_stack = self.stack
		self.stack = self.stack.push_frame()

		try:
			for statement in node.statements:
				self.interpret_statement(statement)
		finally:
			pass#self.stack = previous_stack

	def interpret_if_statement(
		self,
		node: IfStatement_Node,
	) -> None:
		if truthy(self.eval_rvalue(node.condition)):
			self.interpret_statement_block(node.then_block)

		elif node.else_clause is not None:
			self.interpret_statement_block(node.else_clause)

	def interpret_for_statement(
    self,
    node: ForStatement_Node,
) -> None:
		previous_stack = self.stack
		self.stack = self.stack.push_frame()

		try:
			if node.init is not None:
				self.eval_rvalue(node.init.init)

			while True:
				if node.condition is not None:
					if not truthy(
						self.eval_rvalue(node.condition.cond)
					):
						break

				self.interpret_statement(node.body)

				if node.step is not None:
					self.eval_rvalue(node.step.step)

		finally:
			pass  # Intentionally retaining stack frames for debugging.

	def interpret_while_statement(
		self,
		node: WhileStatement_Node,
	) -> None:
		while truthy(self.eval_rvalue(node.condition)):
			self.interpret_statement(node.body)

	# --------------------------------------------------
	# FUNCTIONS

	def interpret_function_call(
		self,
		node: FuncCall_Node,
	):



		print(f"node.args:{node.args}")

		arguments = []

		if node.args is not None:
			for arg in node.args.args:
				arguments.append(self.eval_rvalue(arg))



		entry = node.function_entry

		if entry is None:
			name = identifier_name(node.callee)

			function = self.user_functions.get(name)

			if function is not None:
				return self.interpret_user_function(
					function,
					arguments,
				)

			entry = self.functions.resolve_by_name(name)

		implementation = entry.body

		if callable(implementation):
			return implementation(*arguments)

		if isinstance(implementation, FunctionDefinition_Node):
			return self.interpret_user_function(
				implementation,
				arguments,
			)

		raise TypeError(
			f"Invalid implementation for {entry.name}: "
			f"{type(implementation).__name__}"
		)

	def interpret_user_function(
		self,
		function: FunctionDefinition_Node,
		arguments: list[CTypeInstance],
	):
		if len(arguments) != len(function.parameters):
			raise TypeError(
				f"{identifier_name(function.name)} expects "
				f"{len(function.parameters)} arguments, "
				f"got {len(arguments)}"
			)

		previous_stack = self.stack
		self.stack = self.stack.push_frame()

		try:
			for parameter, argument in zip(
				function.parameters,
				arguments,
			):
				parameter_name = identifier_name(parameter.name)

				parameter_semantic_type = self.type_table.get(
					parameter.type.typename
				)

				argument = self.coerce_runtime_value(
					argument,
					parameter_semantic_type,
				)

				self.stack.alloca(
					parameter_name,
					self.runtime_type(parameter_semantic_type),
					argument,
				)

			try:
				self.interpret_statement_block(function.body)

			except ReturnSignal as signal:
				return signal.value

			return None

		finally:
			pass #self.stack = previous_stack

	# --------------------------------------------------
	# ENTRY POINT

	def execute(self) -> None:
		candidates: list[FunctionDefinition_Node] = []

		for function in self.user_functions.values():
			for decorator in function.decorators:
				if decorator.type == "entry":
					candidates.append(function)

		if not candidates:
			raise RuntimeError(
				"No @entry function was found"
			)

		if len(candidates) > 1:
			raise RuntimeError(
				"Multiple @entry functions were found"
			)

		function = candidates[0]

		if function.parameters:
			raise TypeError(
				f"Entry point `{identifier_name(function.name)}` "
				"must not take arguments"
			)

		self.interpret_user_function(function, [])
















source = r"""
@entry
void main() {
	i32 i = 0;
	print_i32(factorial(5));
}

i32 factorial(i32 n) {
    if(n % (2 == 2)) {
		return 1;
	}

	return 0;

}

"""


def std_print_i32(value: ctypes.c_int32) -> None:
	print(value.value)


def std_result_test() -> ctypes.c_int32:
	return ctypes.c_int32(48)


if __name__ == "__main__":
	# Create the parser and primitive type table.
	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()

	primitive_type_table = ResolvedTypeTable(
		unresolved_types=[],
		primitive_types=primitive_types,
	)

	default_functions = FunctionTable()

	default_functions.register_native_function(
		NativeFunction(
			name="print_i32",
			parameter_types=[i32_t],
			return_type=void_t,
			implementation=std_print_i32,
		)
	)

	# Optional native test function.
	default_functions.register_native_function(
		 NativeFunction(
			 name="result",
			 parameter_types=[],
			 return_type=i32_t,
			 implementation=std_result_test,
		 )
	)

	# Parse and validate the program.
	status = validate(
		source,
		parser,
		transformer,
		default_functions,
		primitive_type_table,
	)

	#if status:
	#	print(status.message)
	#	raise SystemExit(1)

	# Construct the interpreter.
	interpreter = ESLInterpreterContext(
		status.AST,
		primitive_type_table,
		default_functions,
	)

	# Execute the entry point.
	interpreter.execute()

	print("dump:")

	# Inspect remaining global state.
	interpreter.stack.dump()
