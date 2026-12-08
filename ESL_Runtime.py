from __future__ import annotations

import ctypes

from ESL_AST_Nodes import *
from ESL_IR_Types import *


class RT_TypeTable:
	"""Type registry for interpreter"""

	def __init__(self):
		self.types: dict[str, CType] = {}

	def get(self, name: str) -> CType:
		try:
			return self.types[name]
		except KeyError:
			raise KeyError(f"Runtime type `{name}` was not registered") from None

	def set(self, name: str, T: CType) -> None:
		self.types[name] = T

	def add_semantic_types(
		self,
		types: dict[str, Type_t]) -> None:
		for name, semantic_type in types.items():
			self.set(name, semantic_type.to_ctypes())




class RT_StackFrame:
	"""A lexical scope containing allocated runtime objects."""

	def __init__(self, parent: RT_StackFrame | None = None):
		self.parent = parent
		self.locals: dict[str, CTypeInstance] = {}

	def push_frame(self) -> RT_StackFrame:
		return RT_StackFrame(self)

	def pop_frame(self) -> RT_StackFrame:
		if self.parent is None:
			raise RuntimeError("Cannot pop the root stack frame")

		return self.parent

	def find_frame(self, name: str) -> RT_StackFrame:
		if name in self.locals:
			return self

		if self.parent is not None:
			return self.parent.find_frame(name)

		raise NameError(f"Undefined variable: {name}")

	def get(self, name: str) -> CTypeInstance:
		frame = self.find_frame(name)
		return frame.locals[name]

	def set(self, name: str, value: CTypeInstance) -> None:
		frame = self.find_frame(name)
		current = frame.locals[name]

		frame.locals[name] = ctypes_class_instance_ctor(
			type(current),
			value)

	def declare(self, name: str, value: CTypeInstance) -> None:
		if name in self.locals:
			raise RuntimeError(f"Variable already declared: {name}")

		self.locals[name] = value

	def alloca(
		self,
		name: str,
		T: CType,
		initial_value=None) -> CTypeInstance:
		if name in self.locals:
			raise RuntimeError(f"Symbol `{name}` already exists in this scope")

		instance = ctypes_class_instance_ctor(T, initial_value)
		self.locals[name] = instance
		return instance

	def dump(self) -> None:
		frame = self
		count = 0

		while frame is not None:
			if frame.locals:
				if count != 0:
					print("-" * 77)

				for name, instance in frame.locals.items():
					if isinstance(instance, ctypes._SimpleCData):
						value = instance.value
					else:
						value = repr(instance)

					indent = "  " * count
					print(
						f"{indent}{name}: "
						f"{type(instance).__name__} = {value}")

			frame = frame.parent
			count += 1

		print("-" * 77)







class ESLRuntime:
	"""
	Runtime environment for ESL.

	Owns runtime type representations, allocated storage,
	and conversions between semantic and runtime values.
	"""

	def __init__(
		self,
		type_table: ResolvedTypeTable):
		self.type_table = type_table

		self.types = RT_TypeTable()
		self.types.add_semantic_types(primitive_types)

		self.stack = RT_StackFrame()

	# --------------------------------------------------
	# TYPE CONVERSION

	def runtime_type(self, semantic_type: Type_t) -> CType:
		assert isinstance(semantic_type, Type_t)

		for name, candidate in self.type_table.types.items():
			if candidate is semantic_type:
				try:
					return self.types.get(name)
				except KeyError:
					break

		return semantic_type.to_ctypes()

	def coerce_value(self, value: CTypeInstance, destination: Type_t) -> CTypeInstance:
		return ctypes_class_instance_ctor(
			self.runtime_type(destination),
			value)

	

	# --------------------------------------------------
	# STRUCTURES

	def register_structure(self, node: StructDefinition) -> None:
		raise NotImplementedError("Structures are not implemented")
		semantic_members = node.to_structure(self.type_table)

		

		def __repr__(instance) -> str:
			members = [
				f"{member_name} = {getattr(instance, member_name)!r}"
				for member_name, *_ in instance._fields_
			]

			return (
				f"struct {type(instance).__name__} "
				f"{{ {', '.join(members)} }}")

		runtime_type = type(
			node.name,
			(ctypes.Structure),
			{
				"_fields_": fields,
				"__repr__": __repr__,
			})

		self.types.set(node.name, runtime_type)

	def declared_type(self, node: Type_Node | str) -> CType:
		name = node if isinstance(node, str) else node.typename
		return self.types.get(name)


def infer_literal_type(value: object) -> Type_t:
		if type(value) is bool:
			return bool_t

		if type(value) is int:
			return i32_t

		if type(value) is float:
			return f64_t

		if type(value) is str:
			encoded = value.encode("utf-8") + b"\0"
			return ArrayType(u8_t, len(encoded))

		raise TypeError(f"Unsupported literal type: {type(value).__name__}")

def expression_ir_type(node, func_table, current_scope, type_table):
    if isinstance(node, Expression_Node):
        return node.ir_type(func_table, current_scope, type_table)

    return infer_literal_type(node, type_table)


def std_print_i32(value: ctypes.c_int32) -> None:
	print(value.value)

print_i32_wrapper = NativeFunction(
	name="print_i32",
	parameter_types=[i32_t],
	return_type=void_t,
	implementation=std_print_i32)
