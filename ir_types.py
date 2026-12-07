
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

from abc import ABC, abstractmethod
from dataclasses import dataclass
from llvmlite import ir
import ctypes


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
		super.__init__(pointee.typename + "*", kwargs)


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
		super.__init__(f"{element_t.typename}[]")

		self.element_type = self.element_t
		self.count = count
		



	def to_llvm_ir(self) -> ir.Type:
		return ir.ArrayType(
			self.element_type.to_llvm_ir(),
			self.count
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

	def get(self, name: str) -> Type_t:
		try:
			return self.types[name]
		except KeyError:
			raise TypeError(f"Unknown type: {name}") from None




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

