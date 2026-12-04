"""Future milestone: tree-walking interpreter."""


from ast_nodes import *
from semantic_analysis import validate
from lark import Tree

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

@dataclass
class ESLInterpreterTypeTable:
	"""Interpreter native type table"""
	ctypes_types: dict[str, ctypes_class]


# TODO: split the interpreter from the context
class ESLInterpreterContext:
	"""The interpreter context is a tree-walking interpreter for ESL. It maintains the current stack frame and type information."""

	# the entire program AST, the current stack frame, and the type information
	program: Tree

	# the current stack frame
	current_stack_frame: ESLInterpreterStackFrame

	# ctypes type information for the interpreter to construct and destruct values
	types: ESLInterpreterTypeTable

	# name -> dict[sig -> def'n]
	functions: dict[str, dict[str, FunctionDefinition_Node]]

	def __init__(self, program: Tree, primitive_types: dict[str, ir.Type]) -> None:
		self.program = program

		# convert all the primitive types to ctype_classes
		self.types = ESLInterpreterTypeTable({})

		for typename, ir_type in primitive_types.items():
			self.types.ctypes_types[typename] = to_ctype_class(ir_type)

		self.current_stack_frame = None

		# push a stack frame for globals
		self.push_stack_frame()

	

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
		
	# allocate a symbol on the interpreter's stack
	def alloca(self, name: str, ir_type: ir.Type) -> None:
		if name in self.current_stack_frame.locals:
			raise RuntimeError(f"Symbol {name} already exists in the current frame!")

		type_name = getattr(ir_type, "name", None)
		ctype_type = self.types.ctypes_types.get(type_name)

		if ctype_type is None:
			ctype_type = to_ctype_class(ir_type)

		self.current_stack_frame.locals[name] = ctype_class_instance_ctor(ctype_type)

	# retreive a symbol
	def get_symbol(self, name: str) -> ctypes_class_instance | None:
		frame = self.current_stack_frame
		while frame is not None:
			if name in frame.locals:
				return frame.locals[name]

			frame = frame.parent

		return None

	# retreive a function
	def get_function(self, name: str) -> callable | None:
		symbol = self.get_symbol(name)
		if symbol is None:
			return None

		return symbol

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
		#raise NotImplementedError("Expression node interpretation not implemented yet.") # for now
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

			
			

	

def create_ctypes_struct(name, members):
    return type(name, (ctypes.Structure,), {
        "_fields_": [
            (member_name, to_ctype_class(member_type))
            for member_name, member_type in members
        ]
    })



# test the interpreter's expression evaluation semantics


if __name__ == "__main__":
	# make the interpreter
	interpreter = ESLInterpreterContext(None, primitive_types)

	# set the ir type
	ir_vec3 = ir.global_context.get_identified_type("vec3")
	ir_vec3.set_body(
		ir.FloatType(),
		ir.FloatType(),
		ir.FloatType()
	)
	# make the ctypes type
	ctypes_vec3 = create_ctypes_struct("vec3", [
		("x", ir.FloatType()),
		("y", ir.FloatType()),
		("z", ir.FloatType())
	])


	print(ctypes_vec3._fields_)
	print(hasattr(ctypes_vec3, "x"))
	print(hasattr(ctypes_vec3(), "x"))

	# define vec3 struct from ir.Type
	# register the type
	interpreter.types.ctypes_types["vec3"] = ctypes_vec3

	# create a vec3 on the stack
	interpreter.alloca("vec3_instance", ir_vec3)

	# set my_vec3.x
	my_vec3 = interpreter.get_symbol("vec3_instance")
	my_vec3.x = 5.0

	print(my_vec3)

	# try to print my_vec3.x via the interpreter
	my_vec3_x_node = UnaryExpression_Node("-",MemberAccess_Node(VarRef_Node("vec3_instance"), "y"))
	my_vec3_x_value = interpreter.interpret_expression_node(my_vec3_x_node)
	print(my_vec3_x_value)
