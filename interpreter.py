"""Future milestone: tree-walking interpreter."""


from ESLTranslator import ESLTransformer
from ast_nodes import *
from config import GRAMMAR_PATH
from semantic_analysis import validate
from frontend import create_parser, print_ast
from lark import Lark, Tree
from utilities import func_signature2

from pprint import pprint # debugging

from type_rules import (
	ctypes_class_instance,
	primitive_types,

	to_ctype_class, # converts ir.Type -> ctype_class
	ctype_class_instance_ctor, # Instantiates a ctype_class
	ctype_class_instance_dtor, # Destroys a ctype_class
	ctype_class_instance_get, # accesses a ctype_class_instance, by reference
)

@dataclass
class ESLInterpreterStackFrame:
	"""Interpreter stack frame"""
	parent: ESLInterpreterStackFrame | None
	locals: dict[str, ctypes_class_instance]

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
                f"{prefix}    {member_type.__name__} {member_name};"
            )

            if issubclass(member_type, ctypes.Structure):
                lines.append(describe_ctype(member_type, indent + 6))

            elif issubclass(member_type, ctypes.Array):
                lines.append(
                    f"{prefix}      element:"
                    f" {member_type._type_.__name__}"
                    f" × {member_type._length_}"
                )

    return "\n".join(lines)



@dataclass
class ESLInterpreterTypeTable:
	"""Interpreter native type table"""
	ctypes_types: dict[str, ctypes_class]

	def __repr__(self):
		result = ""
		for struct_t_name, T in self.ctypes_types.items():
			result += ctypes_class_to_string(T, indent=0)

		return result


# TODO: split the interpreter from the context
class ESLInterpreterContext:
	"""The interpreter context is a tree-walking interpreter for ESL. It maintains the current stack frame and type information."""

	# the entire program AST, the current stack frame, and the type information
	program: Tree

	entry_point: FunctionDefinition_Node

	# the current stack frame
	current_stack_frame: ESLInterpreterStackFrame

	# ctypes type information for the interpreter to construct and destruct values
	types: ESLInterpreterTypeTable

	# name -> dict[sig -> def'n]
	functions: dict[str, dict[str, FunctionDefinition_Node]]

	def __init__(self, program, primitive_types=None):
		self.program = program
		self.staging_types = primitive_types
		self.types = ESLInterpreterTypeTable({})
		self.functions = {}
		self.current_stack_frame = None
		self.entry_point = None
		self.push_stack_frame()

		self.add_types(primitive_types)
		self.register(primitive_types)

	def register(self, primitive_types: dict[str, ir.Type | dict[str, ir.Type]] | None):
		for top_level in self.program.entries:
			match top_level:
				case StructDefinition():
					pass
					#struct_t = top_level.to_structure(primitive_types)
					#assert not isinstance(struct_t, dict), "booo"

					#self.types.ctypes_types[top_level.name.name] = struct_t

					
				case FunctionDefinition_Node():
					print("here")
					params = []
					for parameter in top_level.parameters:
						#NOTE: pretty sure this is gonna need someting passed in so the signatures actually work
						params += [parameter.type.ir_type(None, None, self.staging_types)]



					name = top_level.name
					signature = func_signature2(
						top_level.name,
						params,
						top_level.return_type.ir_type(None, None, self.staging_types)
					)

					self.functions.setdefault(name, {})[signature] = top_level



					decorators = getattr(top_level, "decorators", [])

					for decorator in decorators:
						if decorator.type == "entry":
							if self.entry_point is None:
								self.entry_point = top_level
							else:
								raise RuntimeError("double entry point!!!")
				case Declaration_Node():
					self.current_stack_frame.locals[top_level.id] = to_ctype_class(top_level.type.ir_type(), None)(self.interpret_expression_node(top_level.initializer))

	def add_types(self, primitive_types: dict[str, ir.Type | dict[str, ir.Type]]):
		for typename, ir_type in primitive_types.items():
			T = to_ctype_class(ir_type, typename)
			self.types.ctypes_types[typename] = T

	

	# add a new stack frame
	def push_stack_frame(self) -> None:
		if self.current_stack_frame is None:
			self.current_stack_frame = ESLInterpreterStackFrame(None, {})
			return
		new_frame = ESLInterpreterStackFrame(self.current_stack_frame, {})
		
		self.current_stack_frame = new_frame

	# remove a stack frame
	def pop_stack_frame(self) -> None:
		if self.current_stack_frame is None:
			raise RuntimeError("Attempted to delete an empty call stack.")

		self.current_stack_frame = self.current_stack_frame.parent


	# allocate a symbol on the interpreter's stack. Returns a reference to that symbol
	def alloca(self, name: str, T: ctypes_class, initial_value = None) -> ctypes_class_instance_ref:
		if name in self.current_stack_frame.locals:
			raise RuntimeError(f"Symbol {name} already exists in the current frame!")


		self.current_stack_frame.locals[name] = ctype_class_instance_ctor(T, initial_value)

		# convenience
		return self.current_stack_frame.locals[name]


	# retreive a symbol
	def get_symbol(self, name: str) -> ctypes_class_instance_ref | None:
		frame = self.current_stack_frame
		while frame is not None:
			if name in frame.locals:
				return frame.locals[name]

			frame = frame.parent

		return None


	# retreive a function
	def get_functions(self, signature: str) -> FunctionDefinition_Node | None:
		FunctionDefinition_Node
		raise NotImplementedError("get_function is not implemented!!!")


	# gets the identifier node's value from the stack trace
	def interpret_identifier_node(self, node: Identifier_Node) -> ctypes_class_instance:
		symbol = self.get_symbol(node.name)
		if symbol is None:
			raise RuntimeError(f"Symbol {node.name} not found in the current stack frame.")

		return symbol

	
	# gets the variable reference node's value from the stack trace
	def interpret_var_ref_node(self, node: VarRef_Node) -> ctypes_class_instance:
		symbol = self.get_symbol(node.name)
		if symbol is None:
			raise RuntimeError(f"Symbol {node.name} not found in the current stack frame.")

		return symbol


	def interpret_literal_node(self, node: Literal_Node) -> ctypes_class_instance:
		# get the type of the literal
		literal_type = node.ir_type(None, None, None)
		ctype_type = to_ctype_class(literal_type)

		# create a new instance of the ctype_class
		instance = ctype_class_instance_ctor(ctype_type)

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
		#return interpret_function_node(func, self.current_stack_frame)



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
		type_table = self.types.ctypes_types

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
	program_validation = validate(source, parser, transformer, FunctionTable(), primitive_type_table)


	# make the interpreter
	interpreter = ESLInterpreterContext(
		program_validation.AST,
		primitive_type_table
	)

	print("functions:\n\n\n", interpreter.functions)

	#pprint([{function.name: function.body} for function in interpreter.functions])

	#print_ast(program.AST)
	#print(program.message)

	#print("==================================================")

	# register ir-based types into the interpreter


	vec3_t = interpreter.types.ctypes_types["vec3"]

	#print("\n\n\n\n")
	#print(vec3_t)
	#print(type(vec3_t))
	#print(issubclass(vec3_t, ctypes.Structure))
	#print(interpreter.types.ctypes_types["vec3"])

	# instantiate and initialize
	instance = interpreter.alloca("instance", vec3_t)
	#print(instance.x)
	


	# try to print my_vec3.x via the interpreter
	instance_x_ref= interpreter.interpret_expression_node(MemberAccess_Node(VarRef_Node("instance"), "x"))
	print(instance_x_ref)
