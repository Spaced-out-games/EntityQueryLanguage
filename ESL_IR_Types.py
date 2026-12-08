
"""
ir_types.py

A lightweight, LLVM-inspired intermediate type representation.

Provides:
	- Self-describing types
	- LLVM IR lowering
	- ctypes lowering
	- Type size and alignment
	- ctypes instance construction
	- Pointer construction
	- Array construction through operator overloading
	- Deferred structure type resolution

The current size/alignment implementation assumes a conventional
64-bit target layout.
"""

from __future__ import annotations

import ctypes
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable
from utilities import SemanticError
from llvmlite import ir


# ---------------------------------------------------------------------------
# ctypes aliases
# ---------------------------------------------------------------------------

# A ctypes class.
type ctypes_t = (
	type[ctypes._SimpleCData]
	| type[ctypes.Structure]
	| type[ctypes.Array]
	| type[ctypes._Pointer]
	| None
)

# An instance of a ctypes class.
type ctypes_t_instance = (
	ctypes._SimpleCData
	| ctypes.Structure
	| ctypes.Array
	| ctypes._Pointer
	| None
)

# A pointer/reference instance.
type ctypes_t_instance_ref = ctypes._Pointer


# ---------------------------------------------------------------------------
# ctypes conversion context
# ---------------------------------------------------------------------------

class CTypeContext:
	"""
	Maintains ctypes class identity during conversion.

	Structure classes are cached so that multiple references to the
	same ESL structure reuse the same ctypes class.
	"""

	def __init__(self) -> None:
		self.types: dict[int, ctypes_t] = {}


# ---------------------------------------------------------------------------
# Base type
# ---------------------------------------------------------------------------


class Type_t(ABC):
	typename: str = "void"
	inline: bool = False
	static: bool = False
	mut: bool = False
	const: bool = False
	reference: bool = False

	literal_value: str | int | float | None = None

	def __eq__(self, other: object) -> bool:
		if not isinstance(other, Type_t):
			return NotImplemented

		return self.typename == other.typename

	def __init__(self, typename: str, inline: bool = False, static: bool = False, mut: bool = False, const: bool = False, ref: bool = False):
		self.typename = typename
		self.inline = inline
		self.static = static
		self.mut = mut
		self.const = const
		self.reference = ref


	@abstractmethod
	def to_llvm_ir(self) -> ir.Type:
		raise NotImplementedError

	@abstractmethod
	def size(self) -> int:
		raise NotImplementedError

	@abstractmethod
	def align(self) -> int:
		raise NotImplementedError

	def to_ctypes(self,context: CTypeContext | None = None) -> ctypes_t:
		return _to_ctypes(self, context)

	def instantiate(self,*args,**kwargs) -> ctypes_t_instance:
		"""
		Construct an instance of this type's ctypes representation.
		"""

		ctype = self.to_ctypes()

		if ctype is None:
			raise TypeError(f"Cannot instantiate void type: {self.name}")

		return ctype(*args, **kwargs)

	def as_pointer(self) -> PointerType:return PointerType(self)

	def __mul__(self, count: int) -> ArrayType:
		if not isinstance(count, int) or isinstance(count, bool):
			return NotImplemented

		return ArrayType(self, count)

	def __rmul__(self, count: int) -> ArrayType:
		return self * count





# ---------------------------------------------------------------------------
# Primitive types
# ---------------------------------------------------------------------------



class IntType(Type_t):
	width: int
	signed: bool = True

	def __init__(self, width: int, signed: bool = True, **kwargs):
		if width <= 0:
			raise ValueError("Integer width must be positive")

		if width > 64:
			raise ValueError("Integer width must be <64 bits")

		name = "bool"
		
		if width > 1:
			name = f"i{width}"
		super().__init__(name, kwargs)
		self.width = width
		self.signed = signed




	def to_llvm_ir(self) -> ir.Type:
		return ir.IntType(self.width)

	def size(self) -> int:
		return (self.width + 7) // 8

	def align(self) -> int:
		size = self.size()
		return min(1 << (size - 1).bit_length(), 8)



class FloatType(Type_t):

	def __init__(self, **kwargs):
		super().__init__("f32", kwargs)

	def to_llvm_ir(self) -> ir.Type:
		return ir.FloatType()

	def size(self) -> int:
		return 4

	def align(self) -> int:
		return 4



class DoubleType(Type_t):

	def __init__(self, **kwargs):
		super().__init__("f64", kwargs)


	def to_llvm_ir(self) -> ir.Type:
		return ir.DoubleType()

	def size(self) -> int:
		return 8

	def align(self) -> int:
		return 8



class VoidType(Type_t):

	def __init__(self, **kwargs):
		assert kwargs == {}, "VoidType should have no type qualifiers"
		super().__init__("void")



	def to_llvm_ir(self) -> ir.Type:
		return ir.VoidType()

	def size(self) -> int:
		raise TypeError("Void type has no size")

	def align(self) -> int:
		raise TypeError("Void type has no alignment")


# ---------------------------------------------------------------------------
# Pointer type
# ---------------------------------------------------------------------------


class PointerType(Type_t):
	pointee: Type_t | None = None

	def __init__(self, pointee: Type_t, **kwargs):
		if pointee is None:
			pointee = VoidType()
		super().__init__(pointee.typename + "*", **kwargs)
		self.pointee = pointee


	def to_llvm_ir(self) -> ir.Type:
		if self.pointee is None:
			return ir.PointerType()

		return self.pointee.to_llvm_ir().as_pointer()

	def size(self) -> int:
		return 8

	def align(self) -> int:
		return 8


# ---------------------------------------------------------------------------
# Array type
# ---------------------------------------------------------------------------

class ArrayType(Type_t):
    element_type: Type_t
    count: int

    def __init__(self, element_t: Type_t, count: int):
        if not isinstance(count, int) or isinstance(count, bool):
            raise TypeError("Array size must be an integer")

        if count < 0:
            raise ValueError("Array size cannot be negative")

        super().__init__(f"{element_t.typename}[{count}]")

        self.element_type = element_t
        self.count = count

    def to_llvm_ir(self) -> ir.Type:
        return ir.ArrayType(
            self.element_type.to_llvm_ir(),
            self.count,
        )

    def size(self) -> int:
        return self.element_type.size() * self.count

    def align(self) -> int:
        return self.element_type.align()


# ---------------------------------------------------------------------------
# Structure declarations
# ---------------------------------------------------------------------------


class UnresolvedStructureType:
	"""
	Source-level structure declaration.

	Member values are type names, not Type_t instances.
	This allows declarations to reference types that haven't been resolved.
	"""

	name: str
	members: dict[str, str]


# ---------------------------------------------------------------------------
# Resolved structure type
# ---------------------------------------------------------------------------


class StructureType(Type_t):
	structure_name: str
	members: dict[str, Type_t]

	@property
	def name(self) -> str:
		return self.structure_name

	def to_llvm_ir(self) -> ir.Type:
		return ir.LiteralStructType([
			member.to_llvm_ir()
			for member in self.members.values()
		])

	def size(self) -> int:
		offset = 0

		for member in self.members.values():
			offset = align_up(offset, member.align())
			offset += member.size()

		return align_up(offset, self.align())

	def align(self) -> int:
		if not self.members:
			return 1

		return max(member.align() for member in self.members.values())


# ---------------------------------------------------------------------------
# ctypes conversion implementation
# ---------------------------------------------------------------------------

def _to_ctypes(target: Type_t, context: CTypeContext | None = None) -> ctypes_t:

	if context is None:
		context = CTypeContext()

	# Reuse an existing conversion.
	cached = context.types.get(id(target))

	if cached is not None:
		return cached

	match target:

		# ---------------------------------------------------------------
		# Integers
		# ---------------------------------------------------------------

		case IntType(width=1):
			return ctypes.c_bool

		case IntType(width=8, signed=True):
			return ctypes.c_int8

		case IntType(width=8, signed=False):
			return ctypes.c_uint8

		case IntType(width=16, signed=True):
			return ctypes.c_int16

		case IntType(width=16, signed=False):
			return ctypes.c_uint16

		case IntType(width=32, signed=True):
			return ctypes.c_int32

		case IntType(width=32, signed=False):
			return ctypes.c_uint32

		case IntType(width=64, signed=True):
			return ctypes.c_int64

		case IntType(width=64, signed=False):
			return ctypes.c_uint64

		case IntType():
			raise TypeError(
				f"Unsupported ctypes integer width: {target.width}"
			)

		# ---------------------------------------------------------------
		# Floating-point types
		# ---------------------------------------------------------------

		case FloatType():
			return ctypes.c_float

		case DoubleType():
			return ctypes.c_double

		# ---------------------------------------------------------------
		# Void
		# ---------------------------------------------------------------

		case VoidType():
			return None

		# ---------------------------------------------------------------
		# Pointers
		# ---------------------------------------------------------------

		case PointerType(pointee=None):
			return ctypes.c_void_p

		case PointerType(pointee=pointee):
			pointee_ctype = _to_ctypes(pointee, context)

			if pointee_ctype is None:
				return ctypes.c_void_p

			return ctypes.POINTER(pointee_ctype)

		# ---------------------------------------------------------------
		# Arrays
		# ---------------------------------------------------------------

		case ArrayType(element_type=element, count=count):
			element_ctype = _to_ctypes(element, context)

			if element_ctype is None:
				raise TypeError("Cannot create an array of void")

			return element_ctype * count

		# ---------------------------------------------------------------
		# Structures
		# ---------------------------------------------------------------

		case StructureType():

			# Create an incomplete structure class first.
			# This is important for forward references and recursive pointers.
			structure = type(
				f"ESL_{target.name}",
				(ctypes.Structure,),
				{}
			)

			context.types[id(target)] = structure

			fields = []

			for member_name, member_type in target.members.items():

				if not member_name.isidentifier():
					raise ValueError(
						f"Invalid ctypes field name: {member_name}"
					)

				member_ctype = _to_ctypes(member_type, context)

				if member_ctype is None:
					raise TypeError(
						f"Structure member {member_name!r} cannot be void"
					)

				fields.append((member_name, member_ctype))

			structure._fields_ = fields

			return structure

		case _:
			raise TypeError(
				f"Cannot convert {target.name} to ctypes"
			)


# ---------------------------------------------------------------------------
# Type utilities
# ---------------------------------------------------------------------------

def align_up(value: int, alignment: int) -> int:
	return (value + alignment - 1) // alignment * alignment


# ---------------------------------------------------------------------------
# Type resolution
# ---------------------------------------------------------------------------

class ResolvedTypeTable:

	

	# a table of resolved structures and primitives
	def __init__(self, unresolved_types: list[UnresolvedStructureType], primitive_types: dict[str, Type_t]) -> None:

		self.types: dict[str, Type_t] = dict(primitive_types)

		declarations = {
			declaration.name: declaration
			for declaration in unresolved_types
		}

		if len(declarations) != len(unresolved_types):
			raise ValueError("Duplicate structure declaration")

		self._declarations = declarations

		for declaration in unresolved_types:
			self._resolve_structure(declaration.name, set())

	def _resolve_structure(self, name: str, resolving: set[str]) -> StructureType:

		existing = self.types.get(name)

		if existing is not None:
			if not isinstance(existing, StructureType):
				raise TypeError(f"{name!r} is not a structure")

			return existing

		if name not in self._declarations:
			raise TypeError(f"Unknown type: {name}")

		if name in resolving:
			raise TypeError(f"Recursive structure by value: {name}")

		resolving.add(name)

		declaration = self._declarations[name]
		resolved_members: dict[str, Type_t] = {}

		for member_name, member_type_name in declaration.members.items():

			member_type = self._resolve_member_type(
				member_type_name,
				resolving
			)

			resolved_members[member_name] = member_type

		resolving.remove(name)

		structure = StructureType(name, resolved_members)
		self.types[name] = structure

		return structure

	def _resolve_member_type(self, type_name: str, resolving: set[str]) -> Type_t:

		if type_name.endswith("*"):

			pointee_name = type_name[:-1]

			if pointee_name in self._declarations:
				return PointerType(
					self._resolve_structure(pointee_name, set())
				)

			pointee = self.types.get(pointee_name)

			if pointee is None:
				raise TypeError(
					f"Unknown pointer target: {pointee_name}"
				)

			return PointerType(pointee)

		if type_name in self.types:
			return self.types[type_name]

		return self._resolve_structure(type_name, resolving)

	def get(self, name: str) -> Type_t | None:


		result = self.types.get(name)
		#if result is None and not handled:
		#	raise NotImplementedError("Check the previous call for a None check on ResolvedTypeTable.get()")
		# raise TypeError(f"Unknown type: {name}")
		return result

	def register(
		self,
		name: str,
		semantic_type: Type_t,
	) -> None:

		if name in self.types:
			raise ValueError(
				f"Type {name!r} is already registered"
			)

		if semantic_type.name != name:
			raise ValueError(
				f"Type name mismatch: {name!r} != "
				f"{semantic_type.name!r}"
			)	

		self.types[name] = semantic_type















CType = type
CTypeInstance = object



@dataclass
class LValue:
	"""
	A reference to a writable storage location. Used in the interpreter

	Reading an lvalue produces its current value. Writing it updates the
	original storage location rather than a temporary copy.
	"""

	load: Callable[[], CTypeInstance]
	store: Callable[[CTypeInstance], None]

	def get(self) -> CTypeInstance:
		return self.load()

	def set(self, value: CTypeInstance) -> None:
		self.store(value)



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

def rvalue_cast(
	self,
	lvalue: LValue,
	rvalue: object,
) -> CTypeInstance:
	return ctypes_class_instance_ctor(
		type(lvalue.get()),
		rvalue,
	)


def get_scalar(value: CTypeInstance):
	"""Extract the Python scalar from a ctypes scalar."""

	if isinstance(value, ctypes._SimpleCData):
		return value.value

	raise TypeError(
		f"{type(value).__name__} is not a scalar ctypes value"
	)


def is_truthy(value: CTypeInstance) -> bool:
	if isinstance(value, ctypes._SimpleCData):
		return bool(value.value)

	raise TypeError(
		f"{type(value).__name__} does not have ESL truthiness"
	)






@dataclass
class ReturnSignal(Exception):
	value: CTypeInstance | None





# ---------------------------------------------------------------------------
# Common type instances
# ---------------------------------------------------------------------------

bool_t = IntType(1, False)

i8_t = IntType(8, True)
i16_t = IntType(16, True)
i32_t = IntType(32, True)
i64_t = IntType(64, True)

u8_t = IntType(8, False)
u16_t = IntType(16, False)
u32_t = IntType(32, False)
u64_t = IntType(64, False)

f32_t = FloatType()
f64_t = DoubleType()
void_t = VoidType()






# ===========================================================================
# Type classification
# ===========================================================================

def is_bool(t: Type_t) -> bool:
	return isinstance(t, IntType) and t.width == 1



def is_int(t: Type_t) -> bool:
	"""Integers, excluding bool."""
	return isinstance(t, IntType) and t.width > 1


def is_float(t: Type_t) -> bool:
	return isinstance(t, (FloatType, DoubleType))


def is_numeric(t: Type_t) -> bool:
	return is_int(t) or is_float(t)


def is_truthy(t: Type_t) -> bool:
	"""Booleans and integers can be used as conditions."""
	return isinstance(t, IntType)


# ===========================================================================
# Type conversions
# ===========================================================================

def classify_float_t(t: Type_t) -> int:
	if isinstance(t, FloatType):
		return 1

	if isinstance(t, DoubleType):
		return 2

	raise TypeError(f"Not a floating-point type: {t.name}")

def is_convertible_to(src: Type_t, dst: Type_t) -> bool:
	"""Implicit conversions: widening, integer-to-bool, and array decay."""

	if src == dst:
		return True

	# Integer-to-bool.
	if isinstance(src, IntType) and isinstance(dst, IntType) and dst.width == 1:
		return True

	# Integer widening.
	if isinstance(src, IntType) and isinstance(dst, IntType):
		return src.width <= dst.width

	# Integer-to-float.
	if isinstance(src, IntType) and is_float(dst):
		return True

	# Float widening.
	if is_float(src) and is_float(dst):
		return classify_float_t(src) <= classify_float_t(dst)

	# Array-to-pointer decay: T[N] -> T*.
	if isinstance(src, ArrayType) and isinstance(dst, PointerType):
		return dst.pointee is None or dst.pointee == src.element_type

	return False


def common_type(a: Type_t, b: Type_t) -> Type_t | None:
	"""Return the common type for a binary operation."""

	if a == b:
		return a

	a_int = isinstance(a, IntType)
	b_int = isinstance(b, IntType)

	if a_int and b_int:
		return a if a.width >= b.width else b

	if is_float(a) and is_float(b):
		return a if classify_float_t(a) >= classify_float_t(b) else b

	if is_float(a) and b_int:
		return a

	if a_int and is_float(b):
		return b

	return None


def smallest_int_type(value: int) -> IntType | None:
	for width in (8, 16, 32, 64):
		lower_bound = -(1 << (width - 1))
		upper_bound = 1 << (width - 1)

		if lower_bound <= value < upper_bound:
			return IntType(width)

	return None


def conversion_cost(src: Type_t, dst: Type_t) -> int:
	"""
	0 = exact match; higher values indicate worse conversions.

	Only meaningful when is_convertible_to(src, dst) is true.
	Used to rank overload candidates.
	"""

	if src == dst:
		return 0

	if isinstance(src, IntType) and isinstance(dst, IntType):
		return 64 if dst.width == 1 else dst.width - src.width

	if isinstance(src, IntType) and is_float(dst):
		return 100 + classify_float_t(dst)

	if isinstance(src, ArrayType) and isinstance(dst, PointerType):
		return 1

	if is_float(src) and is_float(dst):
		return 10 * (
			classify_float_t(dst) - classify_float_t(src)
		)

	raise TypeError(
		f"Cannot calculate conversion cost from {src.name} to {dst.name}"
	)


# ===========================================================================
# Function registration
# ===========================================================================

def get_signature(name: str, return_t: Type_t, arg_Ts: list[Type_t]):

	assert isinstance(arg_Ts, list), f"arg_Ts was of type {type(arg_Ts)}"
	return f"{name}({", ".join(T.typename for T in arg_Ts)})"


class FunctionTableEntry:
	"""A normalized function definition."""

	def __init__(
		self,
		name: str,
		return_t: Type_t,
		arg_Ts: list[Type_t],
		body: FunctionDefinition_Node,
	) -> None:
		assert isinstance(arg_Ts, list), f"arg_Ts was of type {type(arg_Ts)}"
		

		self.name = name
		self.return_t = return_t
		self.arg_Ts = arg_Ts
		self.body = body

		# Return type is deliberately excluded from overload identity.
		self.signature = get_signature(self.name, self.return_t, self.arg_Ts)

	def decorators(self):
		if callable(self.body):
			return []
		
		return self.body.decorators

	def to_dict(self):
		return {
			self.name: [
				{"decorators": self.decorators()},
				{"return_t": self.return_t.typename},
				{"arg_Ts": [T.typename for T in self.arg_Ts]},
				{"body": str(type(self.body).__name__)+"..."}
			]
		}

	def __repr__(self) -> str:
		return str(self.to_dict())


# needs depricated
def register_function(
	functions: FunctionTable,
	function_t: FunctionDefinition_Node,
	type_table: ResolvedTypeTable
) -> FunctionTableEntry:

	return_t = type_table.get(
		function_t.return_type.typename
	)

	if return_t is None:
		raise TypeError(f"Unknown type: {function_t.return_type.typename}")


	arg_Ts = []
	for parameter in function_t.parameters:
		T = type_table.get(parameter.type.typename)

		if T is None:
			raise TypeError(f"Unknown type: {parameter.type.typename}")

		arg_Ts.append(T)
	

	entry = FunctionTableEntry(
		function_t.name,
		return_t,
		arg_Ts,
		function_t
	)

	functions.declare(entry)

	return entry


@dataclass
class NativeFunction:
	name: str
	parameter_types: list[Type_t]
	return_type: Type_t
	implementation: Callable[..., object]

	def signature(self):
		return get_signature(self.name, self.return_type, self.parameter_types)


class FunctionTable:
	def __init__(self, initial_value: dict[str, FunctionTableEntry] | None = None):
		self.items = initial_value.copy() if initial_value is not None else {}

	def has_signature(self, signature: str) -> bool:
		return signature in self.items

	def declare(self, entry: FunctionTableEntry) -> None:
		#if(entry.signature == "main()"):
		#	raise NotImplementedError("first time")
		if self.has_signature(entry.signature):
			raise RuntimeError(
				f"Function with signature {entry.signature} already exists"
			)

		self.items[entry.signature] = entry

	def resolve(
		self,
		name: str,
		arg_Ts: list[Type_t],
	) -> FunctionTableEntry:
		matches = [
			entry
			for entry in self.items.values()
			if entry.name == name and entry.arg_Ts == arg_Ts
		]

		if not matches:
			raise SemanticError(
				f"undefined function `{name}` with arguments "
				f"{[T.typename for T in arg_Ts]}"
			)

		if len(matches) > 1:
			raise SemanticError(
				f"ambiguous function call `{name}`"
			)

		return matches[0]

	def register_native_function(self,function: NativeFunction) -> None:
		
		assert isinstance(function.parameter_types, list), f"parameter_types was of type {type(function.parameter_types)}"

		entry = FunctionTableEntry(
			function.name,
			function.return_type,
			function.parameter_types,
			function.implementation,
		)

		self.declare(entry)

	def clone(self):
		return FunctionTable(self.items)


	def resolve_by_name(self, name: str) -> FunctionTableEntry:
		matches = [
			entry
			for entry in self.items.values()
			if entry.name == name
		]

		if len(matches) != 1:
			raise RuntimeError(
				f"Expected exactly one overload of `{name}`, "
				f"found {len(matches)}"
			)

		return matches[0]

	def resolve_by_signature(self, signature: str) -> FunctionTableEntry:
		entry = self.items.get(signature)

		if entry is None:
			raise RuntimeError(
				f"Function signature not found: `{signature}`"
			)

		return entry


def find_entry_points(
	functions: FunctionTable
) -> list[FunctionTableEntry]:
	"""Find all functions decorated with @entry."""

	candidates = []

	for overloads in functions.values():
		for function in overloads:
			for decorator in function.decorators():
				if decorator.type == "entry":
					candidates.append(function)

	return candidates


# ===========================================================================
# Type registration
# ===========================================================================


"""
class TypeTable(ResolvedTypeTable):


	def __init__(self, unresolved_types: list[UnresolvedStructureType] | None = None, primitives: dict[str, Type_t] | None = None) -> None:

		if primitives is None:
			primitives = primitive_types

		super().__init__(
			unresolved_types or [],
			primitives
		)

	# typeof(T.member)
	def member_type(self, struct_t_name: str, member: str) -> Type_t:

		structure = self.get(struct_t_name)

		if not isinstance(structure, StructureType):
			raise SemanticError(
				f"type `{struct_t_name}` is not a structure"
			)

		try:
			return structure.members[member]
		except KeyError:
			raise SemanticError(
				f"type `{struct_t_name}` has no member `{member}`"
			) from None

	# Given a node, 
	def qualified_ir_type(self, node) -> Type_t:

		if node is None or node.typename == "void":
			return void_t

		if self

		try:
			target = self.get(node.typename)
		except TypeError:
			raise SemanticError(
				f"type `{node.typename}` does not exist"
			) from None

		# Array construction precedes pointer construction.
		if node.array_size is not None:
			target = ArrayType(target, node.array_size)
		elif node.reference:
			target = PointerType(target)

		return target
"""

# ===========================================================================
# Primitive type definitions
# ===========================================================================

primitive_types: dict[str, Type_t] = {
	"void": void_t,

	"bool": bool_t,
	"char": i8_t,

	"i8": i8_t,
	"i16": i16_t,
	"i32": i32_t,
	"i64": i64_t,

	"u8": u8_t,
	"u16": u16_t,
	"u32": u32_t,
	"u64": u64_t,

	"f32": f32_t,
	"f64": f64_t,
}


# ===========================================================================
# ctypes lowering
# ===========================================================================
#
# ctypes conversion now belongs to ir_types.py.
#
# Use:
#	 target.to_ctypes()
#	 target.instantiate(...)
#
# This module should not maintain a second LLVM-to-ctypes conversion path.
def coerce(src: object, dest: Type_t) -> Type_t | None:
	if isinstance(src, Type_t):
		if not is_convertible_to(src, dest):
			return None

		# Already has a semantic type; no literal value to preserve.
		return dest

	match dest:
		case IntType():
			if type(src) is not int:
				return None

			result = IntType(dest.width, dest.signed)
			result.literal_value = src
			return result

		case FloatType() | DoubleType():
			if type(src) is not float:
				return None

			result = type(dest)()
			result.literal_value = src
			return result

		case ArrayType():
			# String literal coercion goes here.
			return None

		case _:
			return None
