from __future__ import annotations

from llvmlite import ir
from utilities import SemanticError
from typing import TYPE_CHECKING
from pprint import pprint

if TYPE_CHECKING:
	from ast_nodes import FunctionDefinition_Node

def is_bool(t: ir.Type) -> bool:
	return isinstance(t, ir.IntType) and t.width == 1


def is_int(t: ir.Type) -> bool:
	"""Integers, excluding bool."""
	return isinstance(t, ir.IntType) and t.width > 1


def is_float(t: ir.Type) -> bool:
	return isinstance(t, (ir.HalfType, ir.FloatType, ir.DoubleType))


def is_numeric(t: ir.Type) -> bool:
	return is_int(t) or is_float(t)


def is_truthy(t: ir.Type) -> bool:
	"""Booleans and integers can be used as conditions."""
	return isinstance(t, ir.IntType)


def classify_float_t(t: ir.Type) -> int:
	if isinstance(t, ir.HalfType):
		return 0
	if isinstance(t, ir.FloatType):
		return 1
	return 2  # DoubleType


def is_convertible_to(src: ir.Type, dst: ir.Type) -> bool:
	"""Implicit conversions: widening only, plus i<X> -> bool."""
	if src == dst:
		return True

	if isinstance(src, ir.IntType) and isinstance(dst, ir.IntType):
		# int -> bool is allowed (truthiness); otherwise only widen
		return dst.width == 1 or src.width <= dst.width

	if isinstance(src, ir.IntType) and is_float(dst):
		return True

	if isinstance(dst, ir.IntType) and is_float(src):
		return True

	if is_float(src) and is_float(dst):
		return classify_float_t(src) <= classify_float_t(dst)

	# array-to-pointer decay: T[N] -> T*  (e.g. a string literal passed as `char*`)
	if isinstance(src, ir.ArrayType) and isinstance(dst, ir.PointerType):
		pointee = getattr(dst, "pointee", None)   # opaque pointers have no pointee
		return pointee is None or pointee == src.element

	return False


def common_type(a: ir.Type, b: ir.Type) -> ir.Type | None:
	"""The type both operands are converted to for a binary operation, or None."""
	if a == b:
		return a

	a_int, b_int = isinstance(a, ir.IntType), isinstance(b, ir.IntType)

	if a_int and b_int:
		return a if a.width >= b.width else b
	
	if is_float(a) and is_float(b):
		return a if classify_float_t(a) >= classify_float_t(b) else b
	
	if is_float(a) and b_int:
		return a
	
	if a_int and is_float(b):
		return b

	return None

def smallest_int_type(value: int) -> ir.IntType | None:
	for width in (8, 16, 32, 64):
		lower_bound = -(1 << (width - 1))
		upper_bound =  (1 << (width - 1))

		if lower_bound <= value < upper_bound:
			return ir.IntType(width)
	# doesn't fit in 64 bits
	return None


def conversion_cost(src: ir.Type, dst: ir.Type) -> int:
	"""0 = exact match; bigger = worse implicit conversion.

	Only meaningful when is_convertible_to(src, dst); used to rank overloads.
	"""
	if src == dst:
		return 0
	if isinstance(src, ir.IntType) and isinstance(dst, ir.IntType):
		return 64 if dst.width == 1 else dst.width - src.width   # truthiness is the worst int conversion
	if isinstance(src, ir.IntType):							  # int -> float
		return 100 + classify_float_t(dst)
	if isinstance(src, ir.ArrayType):							# array -> pointer decay
		return 1
	return 10 * (classify_float_t(dst) - classify_float_t(src))			# float -> wider float



class FunctionTableEntry:
	"""A normalized function definition."""

	def __init__(
		self,
		name: str,
		return_t: ir.Type,
		arg_Ts: list[ir.Type],
		body: FunctionDefinition_Node,
	):
		assert str(type(body)) != "<class 'ast_nodes.StatementBlock_Node'>", "hey"
		self.name = name
		self.return_t = return_t
		self.arg_Ts = tuple(arg_Ts)
		self.body = body

		# Return type is deliberately excluded from overload identity.
		self.signature = (
			f"{name}("
			+ ", ".join(str(T) for T in self.arg_Ts)
			+ ")"
		)

	
	def decorators(self) -> "DecoratorList":
		return self.body.decorators
	def to_dict(self):
		return {
			"signature": self.signature,
			self.name: {
				"return_t": self.return_t,
				"arg_Ts": self.arg_Ts,
				"body": type(self.body)
			}
		}


	#def __repr__(self):
	#	return f"{self.signature} -> {self.return_t}"





#class FunctionOverloadTable:
#	"""Every overload of a single function name."""

#	def __init__(self, name: str):
#		self.name = name
#		self.overloads: FunctionTable = {}

#	def __contains__(self, signature: str) -> bool:
#		return signature in self.overloads

#	def __iter__(self):
#		return iter(self.overloads.values())

#	def __len__(self) -> int:
		return len(self.overloads)
#
#	def insert(self, entry: FunctionTableEntry) -> None:
#		if entry.name != self.name:
#			raise ValueError("Function name does not match overload table")

#		if entry.signature in self:
#			raise SemanticError(
#				f"function `{entry.signature}` was already defined"
#			)

#		self.overloads[entry.signature] = entry

#	def resolve(self, arg_types: list[ir.Type]) -> FunctionTableEntry:
#		"""Resolve an overload using exact argument type matching."""

#		for entry in self:
#			if len(entry.arg_Ts) != len(arg_types):
#				continue
#
#			if all(
#				expected == actual
#				for expected, actual in zip(entry.arg_Ts, arg_types)
#			):
#				return entry

#		signature = ", ".join(str(T) for T in arg_types)
#
#		raise SemanticError(
#			f"no matching overload for `{self.name}({signature})`"
#		)
#
#	def clone(self):
#		result = FunctionOverloadTable(self.name)
#		result.overloads.update(self.overloads)
#		return result


class FunctionTable():
	_items: dict[str, FunctionTableEntry] = {}
	def resolve(self, sig: str) -> FunctionTableEntry | None:
		return self._items.get(sig)

	def register(self, entry: FunctionTableEntry) -> str:
		signature = entry.signature

		self._items[signature] = entry
		return signature

	def keys(self):
		return self._items.keys()

	def items(self):
		return self._items.items()

	def values(self):
		return self._items.values()

	def __repr__(self):
		return str(self._items)



#class FunctionTable(dict[str, FunctionOverloadTable]):
#	"""Maps a function name to its overloads."""
#
#	def has_signature(self, name: str, signature: str) -> bool:
#		return table is not None and signature in table
#
#	def declare(self, name: str, signature: str, fn: FunctionDefinition_Node) -> None:
#		if name not in self:
#			self[name] = FunctionOverloadTable(name)
#		self[name].insert(signature, fn)
##	def declare_function_entry(self, entry: FunctionTableEntry):
#
#		self.declare(entry.name, entry.signature, entry.body)
#
#	def resolve(self, name: str, arg_types: list[ir.Type]) -> ir.Function:
#
##		print(self.items())
#
#		table = self.get(name)
#		if table is None:
#			raise SemanticError(f"undefined function `{name}`")
#		return table.resolve(arg_types)
#
#	def clone(self):
#		result = FunctionTable()
#		result.update(self)
#		return result

primitive_types = {
	"void": ir.VoidType(),

	"bool": ir.IntType(1),
	"char": ir.IntType(8),

	"i8": ir.IntType(8),
	"i16": ir.IntType(16),
	"i32": ir.IntType(32),
	"i64": ir.IntType(64),

	"u8": ir.IntType(8),
	"u16": ir.IntType(16),
	"u32": ir.IntType(32),
	"u64": ir.IntType(64),
	"f32": ir.FloatType(),
	"f64": ir.DoubleType(),

}

# I like static typing a lot...helps drown out the noise. Will use if this thing goes to shit
#type ESLPrimitiveType = ir.Type
#type ESLStructureType = dict[str, ESLType]
#type ESLType = ESLPrimitiveType | ESLStructureType

# structured and primitive types, break in case of emergency
#type ESL_TypeDescription = ir.Type | dict[str, ir.Type | dict[str, ir.Type]]


# For interpreters, we can just inherit from the llvmlite types and add instance() 
# method to create a ctypes instance of the type. 

class TypeTable(dict[str, ir.Type]):
	def __init__(self, primitives: dict = {}):
		super().__init__()
		self.context = ir.Context()
		# not actually the members lol
		self.members: dict[str, tuple[int, ir.Type]]= {}


		self.update(primitives)

	def clone(self):
		result = TypeTable()
		result.update(self)
		return result

	# struct_t_def is a StructDefinition but 
	# circular dependencies don't let us get away with typing it.
	def declare_struct(self, struct_t_def) -> None:
		#raise NotImplementedError("halt")
		name = struct_t_def.name.name

		if name in self:
			raise SemanticError(f"type `{name}` already exists")

		# conversion
		structure = struct_t_def.to_structure(self)
	

		# Create the struct layout dictionary and return it

		result = {}


		i = 0
		for k, v in structure.items():
			result[k] = (i, v[1], v[2])
			i = i + 1

		


		self[name] = result

		
		return

	def member_type(self, struct_t_name: str, struct_t: dict, member: str) -> ir.Type:
		
		try:
			
			T = self[struct_t_name]


			return T[member][1]
		except KeyError:
			raise SemanticError(f"type `{struct_t_name}` has no member `{member}`")


	# node is a Type_Node
	def qualified_ir_type(self, node) -> ir.Type:
		if node is None or node.typename == "void":
			return ir.VoidType()
		if self is None:
			raise RuntimeError("`types` was None")
		if node.typename not in self:
			raise SemanticError(f"type `{node.typename}` does not exist")

		t = self[node.typename]
		if node.array_size is not None:		# T[N]& is a reference *to* the array,
			t = ir.ArrayType(t, node.array_size)   # so apply the array first
		elif node.reference:
			t = ir.PointerType(t)
		return t

def is_int(t: ir.Type) -> bool:
	return isinstance(t, ir.IntType) and t.width > 1

def is_float(t: ir.Type) -> bool:
	return isinstance(t, (ir.HalfType, ir.FloatType, ir.DoubleType))

def is_numeric(t: ir.Type) -> bool:
	return is_int(t) or is_float(t)




# interpreter C struct emulation

import ctypes
from typing import Any, TypeAlias

""" Represents a ctypes-based class/struct"""
ctypes_class: TypeAlias = (
	ctypes._SimpleCData # primitive Ts
	| ctypes.Structure # struct T
	| ctypes.Array[ctypes._SimpleCData | ctypes.Structure] # T[]
	| None # void
)


"""Represents a ctypes class/struct descriptor."""

type ctypes_class_instance = (
	ctypes._SimpleCData
	| ctypes.Structure

	| ctypes.Array[ctypes._SimpleCData | ctypes.Structure]
	| None
)

type ctypes_class_instance_ref = ctypes_class_instance

type ctypes_class = (
	type[
		ctypes._SimpleCData
		| ctypes.Structure

		| ctypes.Array[ctypes._SimpleCData | ctypes.Structure]
	]
	| None
)

# creates an anonymous structure
def create_ctypes_structure_t(
	members: dict[str, tuple[int, type, Any | None]],
	name: str
) -> type[ctypes.Structure]:

	ctypes_members = []
	i = 0


	#raise NotImplementedError("eol")


	for key, value in members.items():

		print("\n\n\n\n\n\n\n\n\n")
		assert(len(value) == 3), f"value length was not 3; it was {len(value)}. Value: {value}"
		

		assert isinstance(value[1], ir.FloatType), f"value[1] was type {type(value[1])}; i = {i}"


		ctypes_members.append( (key, to_ctype_class(value[1], name)) )
		i = i + 1


	#raise NotImplementedError("HALT")
	class structure_t(ctypes.Structure):
		_fields_ = ctypes_members
		def __repr__(self):
			members = ", ".join(
				f"{name}={getattr(self, name)!r}"
				for name, *_ in self._fields_
			)

			return f"{type(self).__name__}({members})"

		def __init__(self):
			super().__init__()

			for key, definition in members.items():
				default = definition[2]

				if default is not None:
					setattr(self, key, default.value)

	structure_t.__name__ = name

	return structure_t


# Generates a ctypes class from an ir.Type
def to_ctype_class(T: ir.Type, name: str | None = None) -> ctypes_class:

	
	match T:
		case ir.VoidType():
			return None

		# Integer types
		case ir.IntType(width=1):
			return ctypes.c_bool
		case ir.IntType(width=8):
			return ctypes.c_int8
		case ir.IntType(width=16):
			return ctypes.c_int16
		case ir.IntType(width=32):
			return ctypes.c_int32
		case ir.IntType(width=64):
			return ctypes.c_int64

		
		case ir.FloatType():
			return ctypes.c_float
		case ir.DoubleType():
			return ctypes.c_double

		# Floating point types
		case ir.FloatType():
			return ctypes.c_float
		case ir.DoubleType():
			return ctypes.c_double

		# Pointers
		case ir.PointerType():
			return ctypes.c_void_p

		# Arrays & Vectors -> ctypes.Array subclass
		case ir.ArrayType() | ir.VectorType():
			element_t = to_ctype_class(T.element)
			if element_t is None:
				raise TypeError("Cannot create an array or vector of void")
			return element_t * T.count

		# Structs -> dynamically generated ctypes.Structure subclass
		case dict():
			#raise ValueError("SUP")
			if name is None:
				raise ValueError("name was None")
			return create_ctypes_structure_t(T, name)

		case tuple():
			raise NotImplementedError(f"ir tuple: {[item for item in T]}")
		
		case _:
			#if type(T)
			raise NotImplementedError(f"Unsupported LLVM IR type: {T}")
			

def register_function(functions: FunctionTable, function_t: FunctionDefinition_Node, type_table: TypeTable) -> FunctionTableEntry:

	return_t = function_t.return_type.ir_type(None, None, type_table)
	arg_Ts = []
	for parameter in function_t.parameters:
		arg_Ts += [parameter.type.ir_type(None, None, type_table)]

	name = function_t.name

	fn_entry = FunctionTableEntry(name, return_t, arg_Ts, function_t)


	# finally, register the function
	functions.register(fn_entry)

def find_entry_points(functions: FunctionTable) -> list[str]:
	# Find all the functions decorated with @entry
	#raise ValueError()

	pprint(functions)
	candidates = []

	for signature, function in functions.items():
		for decorator in function.decorators():
			if decorator.type == "entry":
				candidates.append(signature)

	return candidates
