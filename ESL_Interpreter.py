
from __future__ import annotations

import ctypes
import operator

from config import GRAMMAR_PATH
from ESL_AST_Nodes import *
from ESL_IR_Types import *
from ESL_Backend import ESLBackend
from ESL_AST_Transformer import ESLTransformer
from ESL_Runtime import RT_StackFrame, ReturnSignal, ESLRuntime
from ESL_Semantic_Analysis import validate
from frontend import create_parser
from lark import Tree, ParseTree














# ------------------------------------------------------
# INTERPRETER
# ------------------------------------------------------

class ESLInterpreter(ESLBackend):
	"""
	Tree-walking ESL interpreter.

	Semantic types are Type_t instances.
	Runtime storage is represented by ctypes classes and instances.

	AST traversal and dispatch are inherited from ESLBackend.
	Runtime evaluation is implemented here.
	"""

	runtime: ESLRuntime
	user_functions: dict[str, FunctionDefinition_Node]
	
	def __init__(self, program: Tree, type_table: ResolvedTypeTable, builtin_functions: FunctionTable | None = None):
		functions = (
			builtin_functions
			if builtin_functions is not None
			else FunctionTable()
		)

		super().__init__(
			program,
			type_table,
			functions,
		)

		self.runtime = ESLRuntime(type_table)

		self.user_functions: dict[
			str,
			FunctionDefinition_Node,
		] = {}

		self.prepare_for_execution()

	# --------------------------------------------------
	# SCOPE MANAGEMENT
	# --------------------------------------------------

	def enter_scope(self) -> RT_StackFrame:
		previous_stack = self.runtime.stack
		self.runtime.stack = previous_stack.push_frame()
		return previous_stack

	def leave_scope(self, previous_stack: RT_StackFrame) -> None:
		self.runtime.stack = previous_stack

	# --------------------------------------------------
	# SETUP
	# --------------------------------------------------

	def register_native_function(
		self,
		function: NativeFunction,
	) -> None:
		self.functions.register_native_function(function)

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

		global_symbols = [
			entry
			for entry in self.program.entries
			if isinstance(entry, Declaration_Node)
		]

		# Register all structures before allocating globals.
		for structure in structures:
			self.runtime.register_structure(structure)

		# Keep user function definitions available for calls.
		for function in functions:
			name = function.name

			if name in self.user_functions:
				raise RuntimeError(
					f"Duplicate function definition: {name}"
				)

			self.user_functions[name] = function

		# Allocate global variables.
		for symbol in global_symbols:
			self.visit_declaration(symbol)

	# --------------------------------------------------
	# LVALUES
	# --------------------------------------------------

	def eval_lvalue(self, node: Expression_Node) -> LValue:
		"""
		Resolve an expression to writable storage.

		This is intentionally separate from eval_rvalue.
		Expressions such as literals and function-call results
		are not writable.
		"""

		if isinstance(node, VarRef_Node):
			name = node.name
			frame = self.runtime.stack.find_frame(name)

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

			member_name = node.member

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

				setattr(
					target_instance,
					member_name,
					converted,
				)

			return LValue(load_member, store_member)

		if isinstance(node, IndexExpression_Node):
			parent = self.eval_lvalue(node.left)
			target = parent.get()

			index = get_scalar(self.eval_rvalue(node.index))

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

				if issubclass(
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
	# --------------------------------------------------

	def eval_rvalue(
		self,
		node: Expression_Node,
	) -> CTypeInstance:
		"""
		Evaluate an expression into a runtime value.

		The actual dispatch is inherited from ESLBackend.
		"""
		return self.visit_expression(node)

	# --------------------------------------------------
	# EXPRESSIONS
	# --------------------------------------------------

	def visit_literal(
		self,
		value: object,
	) -> CTypeInstance:
		semantic_type = self.runtime.infer_literal_type(value)
		runtime_type = self.runtime.runtime_type(semantic_type)

		if isinstance(value, str):
			encoded = value.encode("utf-8") + b"\0"
			return runtime_type(encoded)

		return runtime_type(value)

	def visit_variable(self, node: VarRef_Node):
		return self.eval_lvalue(node).get()

	def visit_member_access(self, node: MemberAccess_Node):
		return self.eval_lvalue(node).get()

	def visit_index_expression(self, node: IndexExpression_Node):
		return self.eval_lvalue(node).get()

	def visit_unary_expression(
		self,
		node: UnaryExpression_Node,
	):
		operand = self.eval_rvalue(node.operand)
		value = get_scalar(operand)

		match node.operator:
			case "+":
				return type(operand)(+value)

			case "-":
				return type(operand)(-value)

			case "!":
				return ctypes.c_bool(not is_truthy(operand))

			case "~":
				return type(operand)(~value)

			case _:
				raise RuntimeError(
					f"Unknown unary operator: {node.operator}"
				)

	def visit_binary_expression(
		self,
		node: BinaryExpression_Node,
	):
		# Logical operators short-circuit, just like C.
		if node.operator == "&&":
			lhs = self.eval_rvalue(node.left)

			if not is_truthy(lhs):
				return ctypes.c_bool(False)

			return ctypes.c_bool(
				is_truthy(self.eval_rvalue(node.right))
			)

		if node.operator == "||":
			lhs = self.eval_rvalue(node.left)

			if is_truthy(lhs):
				return ctypes.c_bool(True)

			return ctypes.c_bool(
				is_truthy(self.eval_rvalue(node.right))
			)

		if node.operator == "=":
			target = self.eval_lvalue(node.left)
			value = self.eval_rvalue(node.right)

			target.set(value)
			return target.get()

		lhs = self.eval_rvalue(node.left)
		rhs = self.eval_rvalue(node.right)

		a = get_scalar(lhs)
		b = get_scalar(rhs)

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

	def visit_assignment(
		self,
		node: AssignExpression_Node,
	):
		target = self.eval_lvalue(node.target)
		value = self.eval_rvalue(node.value)

		if node.operator == "=":
			target.set(value)
			return target.get()

		old_value = target.get()

		a = get_scalar(old_value)
		b = get_scalar(value)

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

	def visit_cast(self, node: CastExpression_Node):
		value = self.eval_rvalue(node.target)
		destination_type = self.type_table.get(node.new_type)

		if destination_type is None:
			raise TypeError(f"Unknown type: {node.new_type}")

		return self.runtime.coerce_value(
			value,
			destination_type,
		)

	# --------------------------------------------------
	# DECLARATIONS
	# --------------------------------------------------

	def visit_declaration(
		self,
		node: Declaration_Node,
	):
		name = node.id

		semantic_t = self.type_table.get(node.type.typename)

		if semantic_t is None:
			raise TypeError(f"Unknown type: {node.type.typename}")

		initial_value = None

		if (
			node.initializer is not None
			and node.initializer is not None
		):
			initial_value = self.eval_rvalue(
				node.initializer
			)

			initial_value = self.runtime.coerce_value(
				initial_value,
				semantic_t,
			)

		return self.runtime.stack.alloca(
			name,
			self.runtime.runtime_type(semantic_t),
			initial_value,
		)

	# --------------------------------------------------
	# STATEMENTS
	# --------------------------------------------------

	def visit_if_statement(
		self,
		node: IfStatement_Node,
	) -> None:
		if is_truthy(self.eval_rvalue(node.condition)):
			self.visit_statement_block(node.then_block)

		elif node.else_clause is not None:
			self.visit_statement_block(node.else_clause)

	def visit_for_statement(
		self,
		node: ForStatement_Node,
	) -> None:
		scope = self.enter_scope()
		try:
			if node.init is not None:
				self.eval_rvalue(node.init)

			while True:
				if node.condition is not None:
					if not is_truthy(
						self.eval_rvalue(node.condition)
					):
						break

				self.visit_statement(node.body)

				if node.step is not None:
					self.eval_rvalue(node.step)

		finally:
			self.leave_scope(scope)

	def visit_while_statement(
		self,
		node: WhileStatement_Node,
	) -> None:
		while is_truthy(self.eval_rvalue(node.condition)):
			self.visit_statement(node.body)

	def visit_return_statement(
		self,
		node: ReturnStatement_Node,
	) -> None:
		returned_value = (
			self.eval_rvalue(node.value)
			if node.value is not None
			else None
		)

		raise ReturnSignal(returned_value)

	# --------------------------------------------------
	# FUNCTIONS
	# --------------------------------------------------

	def visit_function_call(
		self,
		node: FuncCall_Node,
	):
		arguments = []

		if node.args is not None:
			for arg in node.args.args:
				arguments.append(self.eval_rvalue(arg))

		entry = node.function_entry

		if entry is None:
			name = node.callee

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
			return self.call_user_function(
				implementation,
				arguments,
			)

		raise TypeError(
			f"Invalid implementation for {entry.name}: "
			f"{type(implementation).__name__}"
		)

	def visit_function_definition_node(self, node: FunctionDefinition_Node) -> None:
		self.functions[node.name] = node

	def call_user_function(
		self,
		function: FunctionDefinition_Node,
		arguments: list[CTypeInstance],
	):
		if len(arguments) != len(function.parameters):
			raise TypeError(
				f"{function.name} expects "
				f"{len(function.parameters)} arguments, "
				f"got {len(arguments)}"
			)

		previous_stack = self.runtime.stack
		self.runtime.stack = previous_stack.push_frame()

		try:
			for parameter, argument in zip(
				function.parameters,
				arguments,
			):
				parameter_name = parameter.name

				parameter_t = self.type_table.get(
					parameter.type.typename
				)

				if parameter_t is None:
					raise TypeError(
						f"Unknown type: {parameter.type.typename}"
					)

				argument = self.runtime.coerce_value(
					argument,
					parameter_t,
				)

				self.runtime.stack.alloca(
					parameter_name,
					self.runtime.runtime_type(parameter_t),
					argument,
				)

			try:
				self.visit_statement_block(function.body)

			except ReturnSignal as signal:
				return signal.value

			return None

		finally:
			self.runtime.stack = previous_stack

	# --------------------------------------------------
	# ENTRY POINT
	# --------------------------------------------------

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
				f"Entry point `{function.name}` "
				"must not take arguments"
			)

		self.call_user_function(function, [])













source = r"""

//struct FTest {
	//i32 x;
	//i32 y = 0;
//};

@entry
void main() {
	i32 i = 0;
	print_i32(factorial(5));
}

i32 factorial(i32 n) {
	//FTest t;
	if(n % (2 == 2)) {
		return 1;
	}
	i32 i = 0;
	for (i = 0; i < 10; i = i + 1) {
	
	}

	return 3;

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


	# Construct the interpreter.
	interpreter = ESLInterpreter(
		status.AST,
		primitive_type_table,
		default_functions,
	)

	# Execute the entry point.
	interpreter.execute()



