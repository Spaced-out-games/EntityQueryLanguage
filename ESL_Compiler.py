from __future__ import annotations

from utilities import CompilerError
from config import GRAMMAR_PATH
from ESL_AST_Nodes import *
from ESL_IR_Types import *
from ESL_Backend import ESLBackend
from ESL_AST_Transformer import ESLTransformer
from ESL_Runtime import ReturnSignal, ESLRuntime
from ESL_Semantic_Analysis import resolve_type_node, validate
from frontend import create_parser
from lark import Tree, ParseTree
from llvmlite import ir

from llvmlite import binding as llvm

def verify_module(module: ir.Module) -> llvm.ModuleRef:
	llvm_module = llvm.parse_assembly(str(module))

	llvm_module.verify()

	return llvm_module

def compile_to_object(
	module: ir.Module,
	**config,
) -> None:

	target_triple = config.get(
		"target_triple",
		"x86_64-w64-windows-gnu",
	)

	output_path = config.get("output_path", "esl_program.obj")
	optimization_level = config.get("optimization_level", 0)

	target = llvm.Target.from_triple(target_triple)
	target_machine = target.create_target_machine(
		opt=optimization_level,
		codemodel="default"
	)

	print("LLVM version:", llvm.llvm_version_info)
	print("Target name:", target.name)
	print("Target description:", target.description)
	print("Target machine triple:", target_machine.triple)
	print("Requested triple:", target_triple)

	module.triple = target_triple
	module.data_layout = str(target_machine.target_data)

	llvm_module = llvm.parse_assembly(str(module))
	llvm_module.verify()

	object_code = target_machine.emit_object(llvm_module)

	print("Target:", target_triple)
	print("Object header:", object_code[:8].hex(" "))

	with open(output_path, "wb") as output:
		output.write(object_code)

	print(f"Object file generated: {output_path}")

# helper types

class IR_StackFrame:
	def __init__(self, parent=None):
		self.parent = parent
		self.locals: dict[str, ir.Value] = {}
	def get_storage(self, name: str) -> ir.Value:
		frame = self.find_frame(name)
		return frame.locals[name]
	def push_frame(self):
		return IR_StackFrame(self)

	def pop_frame(self):
		if self.parent is None:
			raise RuntimeError("Cannot pop the root stack frame")
		return self.parent

	def find_frame(self, name):
		if name in self.locals:
			return self
		if self.parent is not None:
			return self.parent.find_frame(name)
		raise NameError(f"Undefined variable: {name}")

	def get(self, name, builder):
		storage = self.find_frame(name).locals[name]
		return builder.load(storage, name=name)

	def set(self, name, value, builder):
		storage = self.find_frame(name).locals[name]
		builder.store(value, storage)

	def declare(self, name, storage):
		if name in self.locals:
			raise RuntimeError(f"Variable already declared: {name}")
		self.locals[name] = storage




# helper functions

def make_constant(type_t: Type_t, value: object) -> ir.Constant:

	if type_t is void_t:
		raise CompilerError("Cannot create a constant of type void")

	ir_t = type_t.to_llvm_ir()

	

	match type_t:


		case IntType():
			if not isinstance(value, int) or isinstance(value, bool):
				raise CompilerError(
					f"Expected integer initializer for {type_t.typename}"
				)

			return ir.Constant(ir_t, value)

		case FloatType() | DoubleType():
			if not isinstance(value, (int, float)) or isinstance(value, bool):
				raise CompilerError(
					f"Expected floating-point initializer for {type_t.typename}"
				)

			return ir.Constant(ir_t, float(value))

		case ArrayType(element_type=element_type, size=size):
			if not isinstance(value, (list, tuple)):
				raise CompilerError(
					f"Expected array initializer for {type_t.typename}"
				)

			if len(value) != size:
				raise CompilerError(
					f"Array initializer has {len(value)} elements; "
					f"expected {size}"
				)

			elements = [
				make_constant(element_type, element)
				for element in value
			]

			return ir.Constant(ir_t, elements)

		case _:
			raise CompilerError(
				f"Unsupported constant type: {type_t.typename}"
			)

def make_function_binding(module: ir.Module, type_table: ResolvedTypeTable, node: FunctionDefinition_Node, ) -> ir.Function:

	return_type = type_table.get(node.return_type.typename)

	if return_type is None:
		raise CompilerError(
			f"Unknown return type: {node.return_type.typename}"
		)

	argument_types = []

	for parameter in node.parameters:
		param_type = type_table.get(parameter.type.typename)

		if param_type is None:
			raise CompilerError(
				f"Unknown parameter type: {parameter.type.typename}"
			)

		if isinstance(param_type, VoidType):
			raise CompilerError(
				"Function parameters cannot have void type"
			)

		argument_types.append(param_type.to_llvm_ir())

	function_type = ir.FunctionType(
		return_type.to_llvm_ir(),
		argument_types,
	)

	function = ir.Function(
		module,
		function_type,
		name=node.name,
	)

	for argument, parameter in zip(function.args, node.parameters):
		argument.name = parameter.name

	return function




# ------------------------------------------------------
# COMPILER
# ------------------------------------------------------

class ESLCompiler(ESLBackend):

	"""
	LLVM-backed ESL compiler.

	Semantic types are Type_t instances.
	AST traversal and dispatch are inherited from ESLBackend.
	"""

	# members

	

	module: ir.Module
	global_types: dict[str, ir.Type]
	global_functions: dict[str, ir.Function]
	global_variables: dict[str, ir.GlobalVariable]

	user_functions: dict[str, FunctionDefinition_Node]
	builder: ir.IRBuilder | None
	current_function: ir.Function | None
	current_stack: IR_StackFrame

	# initializer

	def __init__(self, program: Tree, type_table: ResolvedTypeTable, builtin_functions: FunctionTable | None = None, **config):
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

			self.module = ir.Module(name="esl_program")	

			# Compiler-side registries
			self.global_types = {}
			self.global_functions = {}
			self.global_variables = {}
			self.user_functions = {}

			# Function compilation state
			self.builder = None
			self.current_function = None
			self.current_stack = IR_StackFrame()

			
			


			llvm.initialize_native_target()
			llvm.initialize_native_asmprinter()
			self.prepare_for_execution()


			llvm_module = verify_module(self.module)

			print("LLVM IR verified successfully!")


			compile_to_object(
				self.module,
				**config,
			)






	# helpers

	def eval_rvalue(self, node: Expression_Node) -> ir.Value | int | float | str:

		match node:
			case VarRef_Node():
				storage = self.eval_lvalue(node)
				return self.builder.load(storage, name=node.name)

			case int() | float() | str() :
				return node

			case Expression_Node():
				print(node.ir_type())
				raise NotImplementedError
				type_t = node.expression.ir_type()

				if type_t is None:
					raise CompilerError(
						f"Unknown type: {node.type.typename}"
					)

				return make_constant(type_t, node.value)

			case _:
				raise NotImplementedError(
					f"eval_rvalue is not implemented for node type "
					f"{type(node).__name__}"
				)

		

		

	def eval_lvalue(self, node: Expression_Node) -> ir.Value:
		"""
		Resolve an expression to writable LLVM storage.

		Returns a pointer to the expression's storage.
		"""

		match node:
			case VarRef_Node():
				return self.current_stack.get_storage(node.name)

			case MemberAccess_Node():
				parent = self.eval_lvalue(node.target)

				# TODO: resolve member's index and LLVM type
				raise NotImplementedError

			case IndexExpression_Node():
				parent = self.eval_lvalue(node.target)
				index = self.eval_rvalue(node.index)
				raise NotImplementedError
			case _:
				raise CompilerError(f"{type(node).__name__} is not an assignable expression")

	
	# Returns a scope
	def enter_scope(self) -> IR_StackFrame:
		previous_stack = self.current_stack
		self.current_stack = previous_stack.push_frame()
		return previous_stack

	# Frees a scope
	
	def leave_scope(self, previous_stack: IR_StackFrame) -> None:
		self.current_stack = previous_stack
	

	def begin_function(self, function: ir.Function) -> None:
			self.current_function = function
	
			entry = function.append_basic_block("entry")
			self.builder = ir.IRBuilder(entry)

	
	def end_function(self) -> None:
		self.builder = None
		self.current_function = None
	

	def create_value(
		self,
		module: ir.Module,
		node: Declaration_Node,
		value_t: type[ir.Value],
		initializer: object = None,
		builder: ir.IRBuilder | None = None,
	) -> ir.Value:

		type_t = resolve_type_node(node.type, self.type_table)

		if type_t is None:
			raise CompilerError(
				f"Type `{node.type.typename}` does not exist"
			)

		if isinstance(type_t, VoidType):
			raise CompilerError("Cannot allocate a value of type void")

		ir_t = type_t.to_llvm_ir()

		if value_t is ir.GlobalVariable:
			value = ir.GlobalVariable(module, ir_t, node.id)
			value.linkage = "internal"
			value.global_constant = not node.type.mut
			value.initializer = (
				make_constant(type_t, initializer)
				if initializer is not None
				else ir.Constant(ir_t, None)
			)

		elif value_t is ir.AllocaInstr:
			if builder is None:
				raise CompilerError("Alloca requires an IRBuilder")

			value = builder.alloca(ir_t, name=node.id)

		else:
			raise CompilerError(
				f"Unsupported LLVM value construction: {value_t}"
			)

		return value

	def make_function(self, node: FunctionDefinition_Node):
		pass	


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

		for structure in structures:
			self.register_structure(structure)

		for function in functions:
			#make_function_binding(module: ir.Module, type_table: ResolvedTypeTable, node: FunctionDefinition_Node)
			binding = make_function_binding(
				self.module,
				self.type_table,
				function,
			)

			entry = self.functions.resolve_by_name(function.name)

			self.global_functions[entry.signature] = binding
			
			self.visit_function_definition_node(function)


		# register all the global variables
		for symbol in global_symbols:

			#symbol.initializer should be a literal here since it's a global
			if not isinstance(symbol.initializer, (str, int, float)):
				raise CompilerError("Unexpected global variable initializer")
			
			global_v_ref = self.create_value(
				self.module,
				symbol,
				ir.GlobalVariable,
				symbol.initializer,
			)

			self.global_variables[symbol.id] = global_v_ref

	
	# visitors

		
	def visit_literal(self, node):
		match node:
			case bool():
				return ir.Constant(
					self.type_table.get("bool").to_llvm_ir(),
					int(node),
				)

			case int():
				return ir.Constant(
					self.type_table.get("i32").to_llvm_ir(),
					node,
				)

			case float():
				return ir.Constant(
					self.type_table.get("f32").to_llvm_ir(),
					node,
				)

			case str():
				return self.create_string_constant(node)

			case _:
				raise TypeError(
					f"Unsupported literal type: {type(node).__name__}"
				)

	def visit_variable(self, node: VarRef_Node) -> ir.Value:
		storage = self.visit_variable_lvalue(node)
		return self.builder.load(storage, name=node.name)

	
	def visit_member_access(self, node: MemberAccess_Node):
		raise NotImplementedError

	def visit_member_access_lvalue(self, node: MemberAccess_Node):
		object_ptr = self.visit_lvalue(node.object)

		member_index = self.resolve_member_index(node)

		return self.builder.gep(
			object_ptr,
			[
				ir.Constant(ir.IntType(32), 0),
				ir.Constant(ir.IntType(32), member_index),
			],
			inbounds=True,
	)

	def visit_index_expression(
		self,
		node: IndexExpression_Node,
	) -> ir.Value:
		raise NotImplementedError("accessing arrays is not implemented!")

		element_ptr = self.visit_index_expression_lvalue(node)

		return self.builder.load(element_ptr)

		
	def visit_unary_expression(self, node: UnaryExpression_Node) -> ir.Value:
		operand = self.visit_expression(node.operand)

		match node.operator:
			# Arithmetic negation
			case "-":
				if isinstance(operand.type, ir.IntType):
					return self.builder.neg(operand)

				if isinstance(operand.type, (ir.FloatType, ir.DoubleType)):
					return self.builder.fneg(operand)

			# Unary plus
			case "+":
				return operand

			# Logical negation
			case "!":
				if not isinstance(operand.type, ir.IntType) or operand.type.width != 1:
					raise CompilerError(
						"Logical negation requires a boolean operand"
					)

				return self.builder.not_(operand)

			# Bitwise complement
			case "~":
				if not isinstance(operand.type, ir.IntType):
					raise CompilerError(
						"Bitwise complement requires an integer operand"
					)

				return self.builder.not_(operand)

			case _:
				raise CompilerError(
					f"Unsupported unary operator: {node.operator}"
				)

		raise CompilerError(
			f"Invalid operand type for unary operator `{node.operator}`: "
			f"{operand.type}"
		)

	def visit_binary_expression(self, node: BinaryExpression_Node) -> ir.Value:
		lhs = self.visit_expression(node.left)
		rhs = self.visit_expression(node.right)

		if lhs.type != rhs.type:
			raise CompilerError(
				f"Binary operand type mismatch: {lhs.type} and {rhs.type}"
			)

		match node.operator:
			# Arithmetic
			case "+":
				return self.builder.add(lhs, rhs)

			case "-":
				return self.builder.sub(lhs, rhs)

			case "*":
				return self.builder.mul(lhs, rhs)

			case "/":
				if isinstance(lhs.type, ir.FloatType | ir.DoubleType):
					return self.builder.fdiv(lhs, rhs)
				return self.builder.sdiv(lhs, rhs)

			case "%":
				if isinstance(lhs.type, ir.FloatType | ir.DoubleType):
					return self.builder.frem(lhs, rhs)
				return self.builder.srem(lhs, rhs)

			# Comparisons
			case "==":
				return self.builder.icmp_signed("==", lhs, rhs)

			case "!=":
				return self.builder.icmp_signed("!=", lhs, rhs)

			case "<":
				return self.builder.icmp_signed("<", lhs, rhs)

			case "<=":
				return self.builder.icmp_signed("<=", lhs, rhs)

			case ">":
				return self.builder.icmp_signed(">", lhs, rhs)

			case ">=":
				return self.builder.icmp_signed(">=", lhs, rhs)

			case _:
				raise CompilerError(
					f"Unsupported binary operator: {node.operator}"
				)

	def visit_variable_lvalue(self, node: VarRef_Node):
		ptr = self.current_stack.get_storage(node.name)

		if ptr is None:
			raise NameError(f"Undefined variable: {node.name}")

		return ptr


	def visit_index_expression_lvalue(
		self,
		node: IndexExpression_Node,
	) -> ir.Value:

		array_ptr = self.visit_lvalue(node.target)
		index = self.visit_expression(node.index)

		if not isinstance(index.type, ir.IntType):
			raise CompilerError("Array index must be an integer")

		# The array pointer should point to an LLVM array.
		array_type = array_ptr.type.pointee

		if not isinstance(array_type, ir.ArrayType):
			raise CompilerError(
				f"Cannot index non-array type: {array_type}"
			)

		zero = ir.Constant(ir.IntType(32), 0)

		return self.builder.gep(
			array_ptr,
			[zero, index],
			inbounds=True,
		)

	def visit_lvalue(self, node: Expression_Node):
		match node:
			case VarRef_Node():
				return self.visit_variable_lvalue(node)

			case MemberAccess_Node():
				return self.visit_member_access_lvalue(node)

			case IndexExpression_Node():
				return self.visit_index_expression_lvalue(node)

			case _:
				raise TypeError(
					f"Expression is not assignable: {type(node).__name__}"
				)
	def visit_assignment(self, node: AssignExpression_Node):
		# Resolve destination storage.
		lhs = self.visit_lvalue(node.target)

		# Evaluate RHS.
		rhs = self.visit_expression(node.value)
		
		
		assert lhs.type.pointee == rhs.type
		
		# Store result.
		self.builder.store(rhs, lhs)

		# Assignment is an expression; return its value.
		return rhs

	def create_string_constant(self, value: str):
		encoded = value.encode("utf-8") + b"\0"
		string_type = ir.ArrayType(ir.IntType(8), len(encoded))

		global_string = ir.GlobalVariable(
			self.module,
			string_type,
			name=self.unique_string_name(),
		)

		global_string.global_constant = True
		global_string.initializer = ir.Constant(
			string_type,
			bytearray(encoded),
		)

		zero = ir.Constant(ir.IntType(32), 0)

		return self.builder.gep(
			global_string,
			[zero, zero],
			inbounds=True,
		)

	def llvm_type_to_esl_name(self, llvm_type: ir.Type) -> str:
		match llvm_type:
			case ir.IntType(width=32):
				return "i32"

			case ir.IntType(width=64):
				return "i64"

			case ir.IntType(width=16):
				return "i16"

			case ir.IntType(width=8):
				return "i8"

			case ir.FloatType():
				return "f32"

			case ir.DoubleType():
				return "f64"

			case _:
				raise CompilerError(
					f"Unsupported LLVM type: {llvm_type}"
				)

	def make_llvm_signature(
	self,
	name: str,
	argument_types: list[ir.Type],
) -> str:

		type_names = [
			self.llvm_type_to_esl_name(t)
			for t in argument_types
		]

		return f"{name}({', '.join(type_names)})"

	def visit_function_call(self, node):
		arguments = [
			self.visit_expression(arg)
			for arg in node.args.args
		]

		signature = self.make_llvm_signature(
			node.callee,
			[arg.type for arg in arguments],
		)

		entry = self.functions.resolve_by_signature(signature)

		# Resolve the LLVM binding, not the semantic entry.
		function = self.global_functions.get(entry.signature)

		if function is None:
			raise CompilerError(
				f"LLVM function binding missing for `{entry.signature}`"
			)

		return self.builder.call(function, arguments)
	
	def visit_cast(self, node: CastExpression_Node):
		raise NotImplementedError
		

	
	def visit_declaration(self, node: Declaration_Node) -> None:
		type_t = resolve_type_node(node.type, self.type_table)

		if isinstance(type_t, VoidType):
			raise CompilerError("Variables cannot have void type")

		ir_t = type_t.to_llvm_ir()
		storage = self.builder.alloca(ir_t, name=node.id)

		if node.initializer is not None:
			value = self.eval_rvalue(node.initializer)

			if not isinstance(value, ir.Value):
				value = make_constant(type_t, value)
			elif value.type != ir_t:
				raise CompilerError(
					f"Initializer type mismatch for `{node.id}`"
				)

			self.builder.store(value, storage)

		self.current_stack.declare(node.id, storage)

	
	def visit_if_statement(self, node: IfStatement_Node):
		return
		raise NotImplementedError

	

		
	def visit_for_statement(
		self,
		node: ForStatement_Node,
	) -> None:
		if self.builder is None or self.current_function is None:
			raise CompilerError("For statement outside a function")

		# Create the loop's lexical scope.
		previous_stack = self.enter_scope()

		try:
			# Evaluate initialization once.
			if node.init is not None:
				self.visit_expression(node.init)

			condition_block = self.current_function.append_basic_block(
				"for.cond"
			)
			body_block = self.current_function.append_basic_block(
				"for.body"
			)
			step_block = self.current_function.append_basic_block(
				"for.step"
			)
			exit_block = self.current_function.append_basic_block(
				"for.end"
			)

			# Enter condition evaluation.
			self.builder.branch(condition_block)

			# Evaluate condition.
			self.builder.position_at_end(condition_block)

			if node.condition is None:
				condition = ir.Constant(ir.IntType(1), 1)
			else:
				condition = self.visit_expression(node.condition)

				if condition.type != ir.IntType(1):
					raise CompilerError(
						"For loop condition must evaluate to bool"
					)

			self.builder.cbranch(
				condition,
				body_block,
				exit_block,
			)

			# Execute loop body.
			self.builder.position_at_end(body_block)
			self.visit_statement_block(node.body)

			# Continue to step unless the body terminated.
			if not self.builder.block.is_terminated:
				self.builder.branch(step_block)

			# Evaluate step expression.
			self.builder.position_at_end(step_block)

			if node.step is not None:
				self.visit_expression(node.step)

			if not self.builder.block.is_terminated:
				self.builder.branch(condition_block)

			# Continue after the loop.
			self.builder.position_at_end(exit_block)

		finally:
			self.leave_scope(previous_stack)

		
	def visit_while_statement(
		self,
		node: WhileStatement_Node,
	) -> None:
		if self.builder is None:
			raise CompilerError("While statement outside a function")

		condition_block = self.current_function.append_basic_block(
			"while.cond"
		)
		body_block = self.current_function.append_basic_block(
			"while.body"
		)
		exit_block = self.current_function.append_basic_block(
			"while.end"
		)

		# Enter the loop.
		self.builder.branch(condition_block)

		# Evaluate the condition.
		self.builder.position_at_end(condition_block)
		condition = self.visit_expression(node.condition)

		if condition.type != ir.IntType(1):
			raise CompilerError(
				"While condition must evaluate to bool"
			)

		self.builder.cbranch(
			condition,
			body_block,
			exit_block,
		)

		# Execute the body.
		self.builder.position_at_end(body_block)
		self.visit_statement_block(node.body)

		# Repeat unless the body already terminated (e.g. return).
		if not self.builder.block.is_terminated:
			self.builder.branch(condition_block)

		# Continue execution after the loop.
		self.builder.position_at_end(exit_block)

		
	def visit_return_statement(
		self,
		node: ReturnStatement_Node,
	) -> None:
		if self.builder is None or self.current_function is None:
			raise CompilerError("Return statement outside a function")

		if node.value is None:
			if not isinstance(self.current_function.function_type.return_type, ir.VoidType):
				raise CompilerError(
					"Non-void function must return a value"
				)

			self.builder.ret_void()
			return

		value = self.visit_expression(node.value)

		expected_type = self.current_function.function_type.return_type

		if value.type != expected_type:
			raise CompilerError(
				f"Return type mismatch: expected {expected_type}, "
				f"got {value.type}"
			)

		self.builder.ret(value)

	# analagous to call_user_function
	def visit_function_definition_node(
	self,
	node: FunctionDefinition_Node,
) -> None:

		entry = self.functions.resolve_by_name(node.name)
		function = self.global_functions.get(entry.signature)

		if function is None:
			raise CompilerError(
				f"Function not registered: {entry.signature}"
			)

		self.begin_function(function)
		function_scope = self.enter_scope()

		try:
			for parameter, argument in zip(node.parameters, function.args):
				storage = self.builder.alloca(
					argument.type,
					name=parameter.name,
				)

				self.builder.store(argument, storage)

				self.current_stack.declare(
					parameter.name,
					storage,
				)

			self.visit_statement_block(node.body)


			if not self.builder.block.is_terminated:
				return_type = self.current_function.function_type.return_type

				if isinstance(return_type, ir.VoidType):
					self.builder.ret_void()
				else:
					raise CompilerError(
						f"Function `{node.name}` must return a value"
					)
		finally:
			self.leave_scope(function_scope)
			self.end_function()


source = r"""

//struct FTest {
	//i32 x;
	//i32 y = 0;
//};


i32 factorial(i32 n) {
	//FTest t;
	if(n % (2 == 2)) {
		return 1;
	}

	i32 i = 0;

	for(i = 0; i < 20; i = i + 1) {
	}

	return 3;

}

@entry
void esl_main() {
	i32[16] vs;
	//vs[0] = 1;
	i32 i = 0;
	i = factorial(5) + (1 * 2);
	//this has to wait
	//print_i32(factorial(5));
}



"""





if __name__ == "__main__":
	# Create the parser and primitive type table.
	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()

	primitive_type_table = ResolvedTypeTable(
		unresolved_types=[],
		primitive_types=primitive_types,
	)

	default_functions = FunctionTable()

	# Parse and validate the program.
	status = validate(
		source,
		parser,
		transformer,
		default_functions,
		primitive_type_table,
	)


	# Construct the interpreter.
	compiler = ESLCompiler(
		status.AST,
		primitive_type_table,
		default_functions,
		target_triple="x86_64-w64-windows-gnu",
		optimization_level=2,
		output_path="PROGRAM.o",
	)

	print(compiler.module)
