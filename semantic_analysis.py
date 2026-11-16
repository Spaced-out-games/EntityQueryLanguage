"""Future milestone: semantic analysis and symbol table."""
# all the nodes
from ast_nodes import *
from ast_nodes import SymbolTable

from llvmlite import ir
# type information
from type_implementation import TypeTable


all_types: TypeTable = TypeTable()

from enum import Enum, auto

class ValueCategory(Enum):
    UNKNOWN = auto()
    LVALUE = auto()
    RVALUE = auto()



binary_operators = ["+", "-", "*", "/", "%", "<<", ">>", "<", "<=", ">", ">=", "==", "!=", "&", "^", "|", "&&", "||"]
assignment_operators = ["+=", "-=", "*=", "/=", "%=", "="]


from type_implementation import FunctionTable




# double checked
def validate_structure_definition(types: TypeTable, node: StructDefinition) -> None:

    # For now, don't worry about node.decorators, node.virtual.
    if not isinstance(node.name, Identifier_Node):
        raise SemanticError("node.name was not an Identifier_Node")

    for member in node.members:
        validate_structure_member(types, member)



    if node.name.name in types:
        raise SemanticError(f"struct `{node.name.name}` was already defined")

	# register the struct type in the type table
    all_types[node.name.name] = ir.LiteralStructType([types[member.type.typename] for member in node.members])


# double checked
def validate_structure_member(types: TypeTable, node: StructMember_Node) -> None:
    typename = node.type.typename
    if typename not in types:
        raise SemanticError(f"struct `{typename}`: member `{node.id}` has invalid type `{node.type}`")

    if not isinstance(node.type.array_size, (int, None)):
        raise SemanticError("type(node.array_size) was not in (int, None)")

    if isinstance(node.type.array_size, int) and node.type.array_size < 0:
        raise SemanticError("Invalid array size")


# double checked
""" Classifies an expression. """
def classify_expression(functions: FunctionDefinition_Node,expr: Expression_Node) -> ValueCategory:
    if isinstance(expr, Literal_Node):
        return ValueCategory.RVALUE

    if isinstance(expr, VarRef_Node):
        return ValueCategory.LVALUE

    if isinstance(expr, MemberAccess_Node):
        return classify_expression(expr.target)

    if isinstance(expr, IndexExpression_Node):
        return classify_expression(expr.target)

    if isinstance(expr, FuncCall_Node):
        if expr in functions:
            return_t = functions[expr].return_type
            if return_t.const: # always an rvalue
                return ValueCategory.RVALUE
            if return_t.typename == "void":
                return ValueCategory.UNKNOWN
            return ValueCategory.LVALUE
        else:
            return ValueCategory.UNKNOWN


    if isinstance(expr, BinaryExpression_Node):
        return ValueCategory.RVALUE

    if isinstance(expr, UnaryExpression_Node):
        return ValueCategory.RVALUE

    raise SemanticError(f"Unknown expression category: {type(expr).__name__}")


# double checked
def validate_identifier(scope: Scope_Node, symbol_id: str, typename: str) -> None:
    
    if(symbol_id is None):
        raise SemanticError("Identifier name was None")
    if(symbol_id == ""):
        raise SemanticError("Identifier name was empty")

    if(typename is None or typename in ["void", ""]):
        raise SemanticError("Type name was None")


    # NOTICE: Identifiers are only produced by struct member declaration and local declarations. 
    # That means we never need to check that it exists in the symbol table. However, we still need to ensure that
    # it only occurs once in the current scope

    # if there's a double-definition, throw
    if(scope.find(symbol_id)):
        raise SemanticError(f"Identifier {symbol_id} was declared more than once in this scope")

    # if the typename isn't registered, throw
    if typename not in all_types:
        raise SemanticError(f"invalid type: type '{typename}' has not been declared at this point of execution")

    # register the variable
    scope.variables[symbol_id] = all_types[typename]
    



# double checked
def validate_varref(scope: Scope_Node, node: VarRef_Node) -> None:

	# make sure the name is an Identifier_Node
    if not isinstance(node.name, str):
        raise SemanticError("node.name was not an Identifier_Node")
    if(node.name == ""):
        raise SemanticError("Identifier name was empty")

    # we are using it so it has to exist in the symbol table.
    if (scope.find_recursive(node.name) is "void"):
        raise SemanticError(f"symbol '{node.name}' was not declared")

	



def validate_type_node(node: Type_Node) -> None:
    if not isinstance(node.typename, Identifier_Node):
        raise SemanticError("type_id was not an Identifier_Node")
    if node.typename.name == "":
        raise SemanticError("type_id was empty")

    if not isinstance(node.inline, bool):
        raise SemanticError("inline was not bool")
    if not isinstance(node.static, bool):
        raise SemanticError("static was not bool")
    if not isinstance(node.mut, bool):
        raise SemanticError("mut was not bool")
    if not isinstance(node.const, bool):
        raise SemanticError("const was not bool")
    if not isinstance(node.reference, bool):
        raise SemanticError("reference was not bool")

    if node.mut and node.const:
        raise SemanticError("const and mut are mutually exclusive")

    if node.array_size is not None and type(node.array_size) is not int:
        raise SemanticError("array_size was not int or None")

    if node.array_size is not None and node.reference:
        raise SemanticError("array and reference types are mutually exclusive")

    if node.array_size is not None and node.array_size <= 0:
        raise SemanticError("array types must have 1 or more elements")



def validate_scope_node(node: Scope_Node) -> None:
    if not isinstance(node.variables, SymbolTable):
        raise SemanticError("variables was not a SymbolTable")

    for key, value in node.variables:
        if not isinstance(value, Type_Node):
            raise SemanticError("variables was not a SymbolTable")

    if not isinstance(node.debug_name, (Identifier_Node, None)):
        raise SemanticError("debug_name was not Identifier_Node or None")

    if not isinstance(node.parent, (Scope_Node, None)):
        raise SemanticError("parent was not Scope_Node or None")



def validate_literal_node(node: Literal_Node):
    if node.value is None:
        raise SemanticError("Literal_Node held no value")

    if not isinstance(node.value, (str, int, float, bool)):
        raise SemanticError("Literal_Node held invalid value type")



def validate_unary_expression(node: UnaryExpression_Node):

    if node.operator not in ["+", "-", "!", "~"]:
        raise SemanticError("Unsupported Unary operator")

    if node.operand is None:
        raise SemanticError("Unary operand was None")

    if not isinstance(node.operand, Expression_Node):
        raise SemanticError("Unary operand was not an expression")

    validate_expression(node.operand)


def validate_binary_expression(node: BinaryExpression_Node) -> None:
    if node.operator not in binary_operators:
        raise SemanticError("Unsupported Unary operator")

    if node.left is None:
        raise SemanticError("left operator was None")

    if not isinstance(node.left, Expression_Node):
        raise SemanticError("left was not an Expression_Node")

    if node.right is None:
        raise SemanticError("right operator was None")

    if not isinstance(node.right, Expression_Node):
        raise SemanticError("right was not an Expression_Node")

    validate_expression(node.left)
    validate_expression(node.right)


def validate_assign_expression(scope: Scope_Node, node: AssignExpression_Node) -> None:

    if node.expression is None:
        raise SemanticError("expression was None")

    if not isinstance(node.expression, Expression_Node):
        raise SemanticError("expression was not an Expression_Node")

    if node.target is None:
        raise SemanticError("target was None")

    if not isinstance(node.target, Expression_Node):
        raise SemanticError("target was not an Expression_Node")
    
    validate_expression(node.expression)

    validate_expression(node.target)

    # here we'd make sure node.target is an lvalue
    value_class =  classify_expression(node.target)

    if value_class == ValueCategory.UNKNOWN:
        raise SemanticError("Unknown value category")
    elif value_class == ValueCategory.RVALUE:
        raise SemanticError("Attempted to assign an rvalue")


def validate_member_access(current_scope: Scope_Node, node: MemberAccess_Node) -> None:
    # null check
    if not isinstance(node.target, Expression_Node):
        raise SemanticError("target was not an expression")

    # first, find the symbol's typename
    typename = node.target.typename(current_scope=current_scope)

	# if the typename is "void", then it can't have members
    if typename == "void":
        raise SemanticError("Attempted to access member of an undefined type")

    # validate the typename
    if not isinstance(typename, str):
        raise SemanticError("Invalid typename: typename was not a string")

    # get the type information

    
def validate_expression(scope: Scope_Node, node: Expression_Node):
    match node:
        case UnaryExpression_Node():
            validate_unary_expression(node)
        case BinaryExpression_Node():
            validate_binary_expression(node)
        case AssignExpression_Node():
            validate_assign_expression(scope, node)
        case MemberAccess_Node():
            validate_member_access(scope, node)
        case IndexExpression_Node():
            """validate_index_expression(node)"""
            
        case FuncCall_Node():
            """validate_func_call(node)"""


            


if __name__ == "__main__":
    from config import POSITIVES, NEGATIVES, SPLITTER
    from frontend import get_blocks, print_block, BlockInfo, BlockIterator




    


    
    

