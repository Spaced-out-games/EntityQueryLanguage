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

# stack frame
@dataclass
class ESLInterpreterStackFrame:
    parent: ESLInterpreterStackFrame | None
    locals: dict[str, ctypes_class_instance]

# type lookup
@dataclass
class ESLInterpreterTypeTable:
    ir_types: TypeTable
    ctypes_types: dict[str, ctypes_class]



class ESLInterpreter:
    entry: Tree
    current_stack_frame: ESLInterpreterStackFrame
    typeinfo: ESLInterpreterTypeTable

    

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
        ctype_type = to_ctype_class(ir_type)
        if name in self.current_stack_frame.locals:
            raise RuntimeError(f"Symbol {name} already exists in the current node!")

        self.current_stack_frame.locals[name] = ctype_class_instance_ctor(ctype_type)

    # retreive a symbol
    def get_symbol(self, name: str) -> ctypes_class_instance | None:
        frame = self.current_stack_frame
        while frame is not None:
            if name in frame.locals:
                return frame.locals[name]

            frame = frame.parent

        return None

        

    def __init__(self, entry: Tree):
        self.entry = entry
        self.typeinfo = ESLInterpreterTypeTable(TypeTable(primitive_types), {})
        # push a stack frame for globals
        self.push_stack_frame()


    

    def eval():
        pass