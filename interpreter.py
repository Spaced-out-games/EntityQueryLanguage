"""Future milestone: tree-walking interpreter."""


from ESLTranslator import ESLTransformer
from ast_nodes import *
from config import GRAMMAR_PATH
from semantic_analysis import validate
from frontend import create_parser, print_ast
from lark import Lark, Tree
from typing import Callable

from pprint import pprint # debugging

from type_rules import (
	ctypes_class_instance,
	primitive_types,

	to_ctype_class, # converts ir.Type -> ctype_class
)




INTEGER_TYPES = {
    ctypes.c_byte, ctypes.c_ubyte,
    ctypes.c_short, ctypes.c_ushort,
    ctypes.c_int, ctypes.c_uint,
    ctypes.c_long, ctypes.c_ulong,
    ctypes.c_longlong, ctypes.c_ulonglong,
}

FLOAT_TYPES = {
    ctypes.c_float,
    ctypes.c_double,
}

NUMERIC_TYPES = INTEGER_TYPES | FLOAT_TYPES | {ctypes.c_bool}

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


def ctypes_class_instance_ctor(T: ctypes_class, initial_value=None):
    if initial_value is None:
        return T()

    if isinstance(initial_value, ctypes._SimpleCData):
        initial_value = initial_value.value

    if isinstance(initial_value, dict):
        return T(**initial_value)

    if isinstance(initial_value, (tuple, list)):
        return T(*initial_value)

    return T(initial_value)




class LiveTypeTable:
	types: dict[str, ctypes_class]

	def __init__(self, types: dict[str, ctypes_class]):
		self.types = types

	def contains(self, name: str) -> bool:
		if name not in self.types:
			return False
		return True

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

	def __repr__(self):
		return f"StackFrame({self.locals!r})"

	def dump(self, indent=0):
		prefix = " " * indent

		for name, value in self.locals.items():
			print(f"{prefix}{name}: {value!r}")

		if self.parent is not None:
			print(f"{prefix}Parent:")
			self.parent.dump(indent + 2)

	def __len__(self):
		return len(self.locals)

	def keys(self):
		return list(self.locals.keys())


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




type NativeInterpreterCallWrapper = Callable[[StackFrame], ctypes_class_instance | None]


def define_native_function(name: Identifier_Node, return_type: Type_Node, parameters: list[Parameter_Node], call_wrapper: NativeInterpreterCallWrapper) -> FunctionDefinition_Node:
    return FunctionDefinition_Node(
        return_type=return_type,
        name=name,
        parameters=parameters,
        body=call_wrapper
    )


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

	# name -> def'n for function overloading
	functions: FunctionTable

	def __init__(self, program: Tree, type_table: TypeTable, default_functions: list[FunctionDefinition_Node]):
		self.program = program
		#self.staging_types = primitive_types

		# Defaults to empty until it's populated by add_types
		self.live_type_table = LiveTypeTable({})
		self.functions = FunctionTable()
		self.stack = StackFrame()
		self.entry_point = None

		self.add_types(primitive_types)
		self.prepare_for_execution(type_table, default_functions)
		

		candidate_entry_points = find_entry_points(self.functions)
		if len(candidate_entry_points) != 1:
			raise RuntimeError("There should only be one entry point! Add @entry to your entry point!")
		self.entry_point = candidate_entry_points[0]


	def run(self):
		self.stack = self.stack.push_frame()
		self.call_function(self.entry_point)

		# remember to uncomment this when you are done!!!
		#self.stack = self.stack.pop_frame()


	def call_function(self, target: str) -> ctypes_class_instance | None:
		func = self.functions.resolve(target)

		if func is None:
			raise NameError(f"Undefined function: {target}")

		# calls the native function
		if callable(func.body.body):
			return func.body(self.stack)

		return self.interpret_statement_block(func.body.body)
		

	def register_structure(self, struct_t: StructDefinition, type_table: TypeTable):
		self.live_type_table.set(struct_t.name.name, to_ctype_class(struct_t.to_structure(type_table), struct_t.name.name))




	
				


	def prepare_for_execution(self, type_table: TypeTable, default_functions: list[FunctionDefinition_Node]):
		assert isinstance(type_table, TypeTable), "type_table was not a TypeTable"

		# get each group of definitions
		struct_trees = [ struct_t for struct_t in self.program.entries if isinstance(struct_t, StructDefinition) ]
		function_trees = []
		for fn in self.program.entries:
			if isinstance(fn, FunctionDefinition_Node):
				function_trees.append (
					FunctionTableEntry (
						fn.name,
						fn.return_type.ir_type(None, None, type_table),
						[parameter.type.ir_type(None, None, type_table) for parameter in fn.parameters],
						fn
					)
				)

		function_trees += default_functions

		global_trees = [ gbl for gbl in self.program.entries if isinstance(gbl, DeclarationStatement_Node) ]

		# debug print them
		print("============================= STRUCTS =============================")
		print_ast(*[tree for tree in struct_trees], False)
		print("============================= FUNCTIONS =============================")

		print_ast([tree for tree in function_trees], False)
		print("============================= GLOBALS =============================")
		print_ast(*[global_def for global_def in global_trees], False)

		# define all the types
		for struct_t in struct_trees:
			self.register_structure(struct_t, type_table)

		# declare all variables
		for gbl in global_trees:
			ctype = self.live_type_table.get(gbl.type.typename)
			initial_value = self.interpret_expression_node(
				gbl.initializer.expression
			) if gbl.initializer else None

			self.stack.alloca(gbl.id, ctype, initial_value)



		for tree in function_trees:
			assert isinstance(tree, FunctionTableEntry)
			id = self.functions.register(tree)
			print(f"registered function with id `{id}`")


		print(self.functions)
		#raise NotImplementedError("boo")





		#return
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
				case DeclarationStatement_Node():
					pass
					#top_level.initializer
					#self.stack.locals[top_level.id] = to_ctype_class(top_level.type.ir_type(None, None, type_table), None)(self.interpret_expression_node(top_level.initializer))

	def add_types(self, primitive_types: dict[str, ir.Type | dict[str, ir.Type]]):
		for typename, ir_type in primitive_types.items():
			T = to_ctype_class(ir_type, typename)
			self.live_type_table.set(typename, T)

	
	def resolve_reference(self, node):
		match node:
			case VarRef_Node():
				return self.stack.get(node.name)

			case MemberAccess_Node():
				target = self.resolve_reference(node.target)
				return getattr(target, node.member)

			case _:
				raise RuntimeError("Expression is not assignable")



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

	def interpret_assign_expression_node(self, node: AssignExpression_Node):
		value = self.interpret_expression_node(node.value)

		match node.target:
			case VarRef_Node():
				ref = self.stack.get(node.target.name)
				ref.value = value.value

			case MemberAccess_Node():
				parent = self.interpret_expression_node(node.target.target)
				setattr(parent, node.target.member, value.value)

			case _:
				raise RuntimeError("Expression is not assignable")

		return value

	def interpret_cast_expression_node(self, node: CastExpression_Node):
		expression = self.interpret_expression_node(node.target)
		source_t = type(expression)
		target_t = self.live_type_table.get(node.new_type)

		if target_t is None:
			raise TypeError("Cannot cast to void")

		if source_t not in NUMERIC_TYPES:
			raise TypeError(f"Cannot cast from {source_t.__name__}")

		if target_t not in NUMERIC_TYPES:
			raise TypeError(f"Cannot cast to {target_t.__name__}")

		value = expression.value

		if target_t in INTEGER_TYPES:
			value = int(value)
		elif target_t in FLOAT_TYPES:
			value = float(value)
		elif target_t is ctypes.c_bool:
			value = bool(value)

		return target_t(value)
	# master expression dispatcher
	def interpret_expression_node(self, node: Expression_Node) -> ctypes_class_instance:
		if node is None:
			return None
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
		elif isinstance(node, AssignExpression_Node):
			return self.interpret_assign_expression_node(node)
		elif isinstance(node, CastExpression_Node):
			return self.interpret_cast_expression_node(node)
		elif isinstance(node, FuncCall_Node):
			print(f"callee: {node.callee}")
			#raise NotImplementedError()
			return self.call_function(node.signature(self.live_type_table))
			#return self.interpret_funccall_node(node)
		elif isinstance(node, Initializer_Node):
			return self.interpret_expression_node(node.expression)
		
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
			case DeclarationStatement_Node():
				self.interpret_declaration(node)
			case IfStatement_Node():
				self.interpret_if_statement(node)
			case ForStatement_Node():
				self.interpret_for_statement(node)

	def interpret_declaration(self, node: DeclarationStatement_Node):
		type_table = self.live_type_table.types

		self.stack.alloca(node.id, type_table[node.type.typename], self.interpret_expression_node(node.initializer.expression) if node.initializer else None)

	def interpret_if_statement(self, node: IfStatement_Node) -> None:
		result = self.interpret_expression_node(node.condition)
		
		if truthy(result):
			self.interpret_statement_block(node.then_block)
		else:
			self.interpret_statement_block(node.else_clause)

	def interpret_for_statement(self, node: ForStatement_Node):
		if node.init is not None:
			self.interpret_expression_node(node.init.init)

		while True:
			condition_result = self.interpret_expression_node(node.condition.cond)

			if not truthy(condition_result):
				break

			self.interpret_statement_block(node.body)

			if node.step is not None:
				self.interpret_expression_node(node.step.step)

	def interpret_statement_block(self, node: StatementBlock_Node) -> None:
		assert isinstance(node, StatementBlock_Node), "not a statement node"
		for statement in node.statements:
			# result != None is our return signal
			result = self.interpret_statement(statement)
			if result is not None:
				return result


source = R"""
const static inline i32 id = 0;
struct vec3 {
	f32 x = 1.0;
	f32 y = 2.0;
	f32 z = 3.0;
	f32 w = 4.0;
};

i32 value(i32 v) {
	return v + 32;
}

@entry
void main() {
	vec3 myvec3;
	i32 x = 527387234;
	i32 y = 413425423;
	i32 z = 532432423;
	i32 sum = (i32)(myvec3.x + myvec3.y + myvec3.z + myvec3.w);
	//print(sum);
	i32 v = value((i32)2);

}

"""



def print_i32(stack: StackFrame) -> None:
	arguments = [stack.get(key) for key in stack.keys()]
	assert len(arguments) == 1
	assert isinstance(arguments[0], ctypes.c_int32)
	print(arguments(0).value)

print_i32_wrapper = define_native_function(
    "print",
    Type_Node("void"),
    [
        Parameter_Node(
            Type_Node("i32"), "value",
        )
    ],
    print_i32,
)


# test the interpreter's expression evaluation semantics


if __name__ == "__main__":

	# create the parser and primitive type table
	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()
	primitive_type_table = TypeTable(primitive_types)



	# parse the program and validate it
	AST = validate(source, parser, transformer, FunctionTable(), primitive_type_table).AST

	# make the interpreter
	interpreter = ESLInterpreterContext(AST, primitive_type_table, [])# [print_i32_wrapper])

	


	vec3_t = interpreter.live_type_table.get("vec3")



	interpreter.run()



	interpreter.stack.dump()

