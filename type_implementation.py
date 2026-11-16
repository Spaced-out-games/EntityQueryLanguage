import llvmlite.binding as llvm # type: ignore[import-not-found]
from llvmlite import ir
from typing import Any



class TypeTable(dict[str, ir.Type]):
    """ Maps a typename -> type"""



class FunctionTable(dict[str, ir.Function]):
    """ Maps a function signature to its function module"""


compiler_primitive_types: TypeTable = TypeTable({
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

})


# For interpreters, we can just inherit from the llvmlite types and add instance() 
# method to create a ctypes instance of the type. 

