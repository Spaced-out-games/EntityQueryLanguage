"""Future milestone: tree-walking interpreter."""


from ESLTranslator import ESLTransformer
from ast_nodes import *
from config import GRAMMAR_PATH
from semantic_analysis import validate
from frontend import create_parser, print_ast
from lark import Lark, Tree

from pprint import pprint # debugging

from type_rules import (
	ctypes_class_instance,
	primitive_types,

	to_ctype_class, # converts ir.Type -> ctype_class
)


# ------------------------------------------------------ FREE FUNCTIONS ------------------------------------------------------

def truthy(value: ctypes_class_instance) -> bool:
	match value:
		case ctypes.c_bool():
			return value.value
		# uint conversion
		case ctypes.c_uint8() | ctypes.c_uint16()| ctypes.c_uint32() | ctypes.c_uint64():
			return value.value != 0
		
		case ctypes.c_int8() | ctypes.c_int16()| ctypes.c_int32() | ctypes.c_int64():
			return value.value != 0

		case ctypes.c_float():
			return value.value != float(0.0)

		case ctypes.c_double():
			return value.value != 0.0

		case ctypes.Array():
			raise ValueError("ctypes.Array types has no truthiness...")

		case ctypes.Structure():
			raise ValueError("ctypes.Structure type has no truthiness...")

		case _:
			raise ValueError(f"value was of type {type(value)} and has no truthiness")


# debug
def ctypes_class_to_string(T: type | None, indent: int = 0) -> str:
	name = "void"
	size = 0
	alignment = 0

	if T is not None:
		size = ctypes.sizeof(T)
		alignment = ctypes.alignment(T)
		name = T.__name__

	prefix = " " * indent
	lines = [
		f"{prefix}{name}",
		f"{prefix}  size: {size} bytes",
		f"{prefix}  alignment: {alignment} bytes\n",
	]

	if T is None:
		return "\n".join(lines)

	if issubclass(T, ctypes.Structure):
		lines.append(f"{prefix}  members:")

		for member_name, member_type, *_ in T._fields_:

			lines.append(
				f"{prefix}	{member_type.__name__} {member_name};"
			)

			if issubclass(member_type, ctypes.Structure):
				lines.append(describe_ctype(member_type, indent + 6))

			elif issubclass(member_type, ctypes.Array):
				lines.append(
					f"{prefix}	  element:"
					f" {member_type._type_.__name__}"
					f" × {member_type._length_}"
				)

	return "\n".join(lines)


def ctypes_class_instance_ctor(T: ctypes_class, initial_value=None) -> ctypes_class_instance:


	if initial_value is None:
		return T()

	if isinstance(initial_value, dict):
		return T(**initial_value)

	if isinstance(initial_value, (tuple, list)):
		return T(*initial_value)
	return T(initial_value)




class LiveTypeTable:
	types: dict[str, ctypes_class]

	def __init__(self, types: dict[str, ctypes_class]):
		self.types = types

	def get(self, name: str) -> ctypes_class | None:
		if name not in self.types:
			raise KeyError(f"Type `{name}` was not found in type registry")

		return self.types[name]

	def set(self, name: str, T: ctypes_class) -> None:
		self.types[name] = T



class StackFrame:
	"""Interpreter stack frame."""

	parent: StackFrame | None
	locals: dict[str, object]

	def __init__(
		self,
		parent: StackFrame | None = None,
		locals: dict[str, object] | None = None,
	):
		self.parent = parent
		self.locals = {} if locals is None else locals




	def push_frame(self) -> StackFrame:
		return StackFrame(self)

	def pop_frame(self) -> StackFrame:
		if self.parent is None:
			raise RuntimeError("Cannot pop the root stack frame")

		return self.parent

	def get(self, name: str) -> object:
		if name in self.locals:
			return self.locals[name]

		if self.parent is not None:
			return self.parent.get(name)

		raise NameError(f"Undefined variable: {name}")

	def set(self, name: str, value: object) -> None:
		if name in self.locals:
			self.locals[name] = value
			return

		if self.parent is not None:
			self.parent.set(name, value)
			return

		raise NameError(f"Undefined variable: {name}")

	def declare(self, name: str, value: object) -> None:
		if name in self.locals:
			raise RuntimeError(f"Variable already declared: {name}")

		self.locals[name] = value

	# allocate a symbol on the stack
	def alloca(self, name: str, T: ctypes_class, initial_value = None) -> ctypes_class_instance_ref:
		if name in self.locals:
			raise RuntimeError(f"Symbol {name} already exists in the current frame!")


		self.locals[name] = ctypes_class_instance_ctor(T, initial_value)

		# convenience
		return self.locals[name]




# TODO: split the interpreter from the context
class ESLInterpreterContext:
	"""The interpreter context is a tree-walking interpreter for ESL. It maintains the current stack frame and type information."""

	# the entire program AST, the current stack frame, and the type information
	program: Tree

	# where the program begins execution (like main() in C)
	entry_point: FunctionDefinition_Node

	# the current stack frame
	stack: StackFrame

	# ctypes type information for the interpreter to construct and destruct values
	live_type_table: LiveTypeTable

	# name -> dict[sig -> def'n] for function overloading
	functions: dict[str, FunctionTableEntry]

	def __init__(self, program, type_table: TypeTable):
		self.program = program
		#self.staging_types = primitive_types

		# Defaults to empty until it's populated by add_types
		self.live_type_table = LiveTypeTable({})
		self.functions = {}
		self.stack = StackFrame()
		self.entry_point = None

		self.add_types(primitive_types)
		self.prepare_for_execution(type_table)


	def register_structure(self, struct_t: StructDefinition, type_table: TypeTable):
		self.live_type_table.set(struct_t.name.name, to_ctype_class(struct_t.to_structure(type_table), struct_t.name.name))




	
				


	def prepare_for_execution(self, type_table: TypeTable):
		assert isinstance(type_table, TypeTable), "type_table was not a TypeTable"

		# get each group of definitions
		struct_trees = [ struct_t for struct_t in self.program.entries if isinstance(struct_t, StructDefinition) ]
		function_trees = []
		for fn in self.program.entries:
			if isinstance(fn, FunctionDefinition_Node):
				function_trees.append(FunctionTableEntry(fn.name, fn.return_type.ir_type(None, None, type_table), [parameter.type.ir_type(None, None, type_table) for parameter in fn.parameters], fn.body))
		global_trees = [ gbl for gbl in self.program.entries if isinstance(gbl, Declaration_Node) ]

		# debug print them
		print("============================= STRUCTS =============================")
		print_ast(*[tree for tree in struct_trees], False)
		print("============================= FUNCTIONS =============================")
		print_ast(*[tree for tree in function_trees], False)
		print("============================= GLOBALS =============================")
		print_ast(*[global_def for global_def in global_trees], False)

		# define all the types
		for struct_t in struct_trees:
			self.register_structure(struct_t, type_table)

		# declare all variables
		for gbl in global_trees:
			gbl_t = gbl.type.ir_type(None, None, type_table)
			self.stack.alloca(gbl.id, gbl_t, self.interpret_expression_node(gbl.initializer.expression))

		# finally, register all the functions...
		self.functions = {tree.name: tree for tree in function_trees}





		return
		for top_level in self.program.entries:
			match top_level:
				case StructDefinition():
					pass
					#struct_t = top_level.to_structure(primitive_types)
					#assert not isinstance(struct_t, dict), "booo"

					#self.live_type_table.ctypes_types[top_level.name.name] = struct_t

					
				case FunctionDefinition_Node():
					pass
					# finished
				case Declaration_Node():
					self.stack.locals[top_level.id] = to_ctype_class(top_level.type.ir_type(), None)(self.interpret_expression_node(top_level.initializer))

	def add_types(self, primitive_types: dict[str, ir.Type | dict[str, ir.Type]]):
		for typename, ir_type in primitive_types.items():
			T = to_ctype_class(ir_type, typename)
			self.live_type_table.set(typename, T)

	




	# gets the identifier node's value from the stack trace
	def interpret_identifier_node(self, node: Identifier_Node) -> ctypes_class_instance:
		symbol = self.get_symbol(node.name)
		if symbol is None:
			raise RuntimeError(f"Symbol {node.name} not found in the current stack frame.")

		return symbol

	
	# gets the variable reference node's value from the stack trace
	def interpret_var_ref_node(self, node: VarRef_Node) -> ctypes_class_instance:
		symbol = self.stack.get(node.name)
		if symbol is None:
			raise RuntimeError(f"Symbol {node.name} not found in the current stack frame.")

		return symbol


	def interpret_literal_node(self, node: Literal_Node) -> ctypes_class_instance:
		# get the type of the literal
		literal_type = node.ir_type(None, None, None)
		ctype_type = to_ctype_class(literal_type)

		# create a new instance of the ctype_class
		instance = ctypes_class_instance_ctor(ctype_type)

		# set the value of the instance
		instance.value = node.value

		return instance


	# master expression dispatcher
	def interpret_expression_node(self, node: Expression_Node) -> ctypes_class_instance:
		# raise NotImplementedError("Expression node interpretation not implemented yet.") # for now
		if isinstance(node, Literal_Node):
			return self.interpret_literal_node(node)
		elif isinstance(node, VarRef_Node):
			return self.interpret_var_ref_node(node)
		elif isinstance(node, Identifier_Node):
			return self.interpret_identifier_node(node)
		elif isinstance(node, UnaryExpression_Node):
			return self.interpret_unary_op_node(node)
		elif isinstance(node, BinaryExpression_Node):
			return self.interpret_binary_op_node(node)
		elif isinstance(node, MemberAccess_Node):
			return self.interpret_member_access_node(node)
		
		else:
			raise RuntimeError(f"Unknown expression node type: {type(node)}")


	def interpret_member_access_node(self, node: MemberAccess_Node) -> ctypes_class_instance:
		target = self.interpret_expression_node(node.target)
		target_t = type(target)
		member_name = node.member

		fields = dict(target_t._fields_)



		field_t = fields[member_name]
		field_value = getattr(target, member_name)

		# if it's a primitive type, return a copy of the value directly
		if issubclass(field_t, ctypes._SimpleCData):
			return field_t(field_value)


		return field_value


	# TODO: finish implementing this!!!
	def interpret_funccall_node(self, node: FuncCall_Node) -> ctypes_class_instance:
		functions = self.get_function(node.callee)
		
		raise NotImplementedError("Function call interpretation not implemented yet.")
		# interpret the function name
		func_name = node.name

		# get the function from the current stack frame
		func = self.get_function(func_name)

		if func is None:
			raise RuntimeError(f"Function {func_name} not found in the current stack frame.")


		# interpret the arguments
		evaluated_args = [self.interpret_expression_node(arg) for arg in node.args]

		# create a new stack frame for the function call
		self.push_stack_frame()

		# here we'd load the arguments into the new stack frame, but that requires looking up the function signature
		# for the argument names so we can bind them. We'll skip that for now


		# call the function with the evaluated arguments
		#return interpret_function_node(func, self.stack)



	def interpret_index_expression_node(self, node: IndexExpression_Node) -> ctypes_class_instance:
		# interpret the left operand
		evaluated_left = self.interpret_expression_node(node.left)

		# interpret the index
		evaluated_index = self.interpret_expression_node(node.index)

		# get the type of the left operand
		left_type = type(evaluated_left)

		# check if the left operand is indexable
		if not hasattr(left_type, "__getitem__"):
			raise RuntimeError(f"Type {left_type} is not indexable.")

		# get the index value
		index_value = evaluated_index.value

		# get the indexed value
		indexed_value = evaluated_left[index_value]

		return indexed_value


	def interpret_unary_op_node(self, node: UnaryExpression_Node) -> ctypes_class_instance:
		# interpret the operand
		evaluated_operand = self.interpret_expression_node(node.operand)

		# get the type of the operand
		operand_type = type(evaluated_operand)
		temp = ctypes.c_bool(0)
		not_temp = ctypes.c_bool(not temp.value)
		match node.operator:
			case '-':
				return operand_type(-evaluated_operand.value)
			case '+':
				return operand_type(+evaluated_operand.value)
			case '!':
				return operand_type(not evaluated_operand.value)
			case '~':
				return operand_type(~evaluated_operand.value)


	def interpret_binary_op_node(self, node: BinaryExpression_Node) -> ctypes_class_instance:
		# interpret the left and right operands
		evaluated_left = self.interpret_expression_node(node.left)
		evaluated_right = self.interpret_expression_node(node.right)

		# get the type of the operands
		left_type = type(evaluated_left)
		right_type = type(evaluated_right)

		match node.operator:
			case '+':
				return left_type(evaluated_left.value + evaluated_right.value)
			case '-':
				return left_type(evaluated_left.value - evaluated_right.value)
			case '*':
				return left_type(evaluated_left.value * evaluated_right.value)
			case '/':
				return left_type(evaluated_left.value / evaluated_right.value)
			case '%':
				return left_type(evaluated_left.value % evaluated_right.value)
			case '==':
				return ctypes.c_bool(evaluated_left.value == evaluated_right.value)
			case '!=':
				return ctypes.c_bool(evaluated_left.value != evaluated_right.value)
			case '<':
				return ctypes.c_bool(evaluated_left.value < evaluated_right.value)
			case '<=':
				return ctypes.c_bool(evaluated_left.value <= evaluated_right.value)
			case '>':
				return ctypes.c_bool(evaluated_left.value > evaluated_right.value)
			case '>=':
				return ctypes.c_bool(evaluated_left.value >= evaluated_right.value)
			case '&&':
				return ctypes.c_bool(evaluated_left.value and evaluated_right.value)
			case '||':
				return ctypes.c_bool(evaluated_left.value or evaluated_right.value)
			case '&':
				return left_type(evaluated_left.value & evaluated_right.value)
			case '|':
				return left_type(evaluated_left.value | evaluated_right.value)
			case '^':
				return left_type(evaluated_left.value ^ evaluated_right.value)
			case '<<':
				return left_type(evaluated_left.value << evaluated_right.value)
			case '>>':
				return left_type(evaluated_left.value >> evaluated_right.value)
			case _:
				raise RuntimeError(f"Unknown binary operator: {node.operator}")



	def interpret_statement(self, node: Statement_Node) -> None:
		match node:
			case ExpressionStatement_Node():
				self.interpret_expression_node(node.expression)
			case Declaration_Node():
				self.interpret_declaration(node)

	def interpret_declaration(self, node: Declaration_Node):
		type_table = self.live_type_table.ctypes_types

		self.alloca(node.id, type_table[node.type], self.interpret_expression_node(node.initializer.expression))

	def interpret_if_statement(self, node: IfStatement_Node) -> None:
		result = self.interpret_expression_node(node.condition)
		
		if truthy(result):
			self.interpret_statement_block(node.then_block)
		else:
			self.interpret_statement_block(node.else_clause)

	def interpret_for_statement(self, node: ForStatement_Node):

		if node.init is not None:
			self.interpret_statement(node.init)

		while True:
			condition_result = self.interpret_expression_node(node.condition)
			if not truthy(condition_result):
				break

			self.interpret_statement_block(node.body)

			if node.increment is not None:
				self.interpret_expression_node(node.increment)

	def interpret_statement_block(self, node: StatementBlock_Node) -> None:
		for statement in node.statements:
			self.interpret_statement(statement)

	









source = R"""
const static inline i32 id = 0;
struct vec3 {
	f32 x = 2.0;
	f32 y;
	f32 z;
	f32 w;
};

@entry
void main() {
	vec3 my_vec3;

	//print(my_vec3.x);
}

"""

# test the interpreter's expression evaluation semantics


if __name__ == "__main__":

	# create the parser and primitive type table
	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()
	primitive_type_table = TypeTable(primitive_types)


	# parse the program and validate it
	AST = validate(source, parser, transformer, FunctionTable(), primitive_type_table).AST


	# make the interpreter
	interpreter = ESLInterpreterContext(AST, primitive_type_table)



	vec3_t = interpreter.live_type_table.get("vec3")

	# instantiate and initialize
	instance = interpreter.stack.alloca("instance", vec3_t)
	#print(instance.x)
	


	# try to print my_vec3.x via the interpreter
	instance_x_ref= interpreter.interpret_expression_node(MemberAccess_Node(VarRef_Node("instance"), "x"))
	print(instance_x_ref)
