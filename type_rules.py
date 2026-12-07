from __future__ import annotations

from dataclasses import dataclass
from pprint import pprint
from typing import TYPE_CHECKING

from utilities import SemanticError
from ir_types import (
	Type_t,
	IntType,
	FloatType,
	DoubleType,
	VoidType,
	PointerType,
	ArrayType,
	StructureType,
	UnresolvedStructureType,
	ResolvedTypeTable,
	bool_t,
	i8_t,
	i16_t,
	i32_t,
	i64_t,
	u8_t,
	u16_t,
	u32_t,
	u64_t,
	f32_t,
	f64_t,
	void_t,
)

if TYPE_CHECKING:
	from ast_nodes import FunctionDefinition_Node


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

	arg_types = [
		type_table.get(parameter.type.typename)
		for parameter in function_t.parameters
	]

	entry = FunctionTableEntry(
		function_t.name,
		return_t,
		arg_types,
		function_t
	)

	functions.declare(entry)

	return entry


from typing import Callable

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

		for entry in self.items.values():
			if entry.name == name:
				print("registered:", entry.arg_Ts)
				print("received:  ", arg_Ts)
				print("equal:     ", entry.arg_Ts == arg_Ts)
				print(
					"type names:",
					[T.typename for T in entry.arg_Ts],
					[T.typename for T in arg_Ts],
				)
				print(
					"identities:",
					[id(T) for T in entry.arg_Ts],
					[id(T) for T in arg_Ts],
				)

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
