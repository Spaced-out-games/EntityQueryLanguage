"""
Semantic analysis and symbol table validation.
"""

from __future__ import annotations
import sys
from ast_nodes import *
from lark import Lark, Transformer
from type_rules import TypeTable, FunctionTable, primitive_types
from type_rules import is_int, is_truthy, is_convertible_to
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any
from pprint import pprint
from utilities import func_signature, SemanticError
from llvmlite import ir

# Windows-specific fix for UTF-8 output in the console
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# note to self: const-correctness is not implemented!!!


@dataclass
class SemanticAnalysisContext:
    scope: Scope_Node
    types: TypeTable
    return_t: ir.Type
    return_ref_t: int

    def child(self, **overrides) -> SemanticAnalysisContext:
        return SemanticAnalysisContext(self.scope, self.types, self.return_t, self.return_ref_t)

ASSIGN_OPS = {"=", "+=", "-=", "*=", "/=", "%="}












class ValueCategory(Enum):
    UNKNOWN = auto()
    LVALUE = auto()
    RVALUE = auto()


# ============================================================
# Value categories
# ============================================================
def classify_expression(expr: Expression_Node, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> ValueCategory:
    """Classifies an expression as an lvalue or an rvalue."""
    if isinstance(expr, VarRef_Node):
        return ValueCategory.LVALUE

    if isinstance(expr, (Literal_Node, BinaryExpression_Node,
                         UnaryExpression_Node, AssignExpression_Node)):
        return ValueCategory.RVALUE

    if isinstance(expr, (MemberAccess_Node, IndexExpression_Node)):
        return classify_expression(expr.target, func_table, current_scope, type_table)

    if isinstance(expr, FuncCall_Node):
        # `T&` is lowered to a pointer, so a function returning a pointer
        # returns a reference, which is an lvalue.
        return_t = expr.ir_type(func_table,current_scope, type_table)
        if return_t == ir.VoidType():
            return ValueCategory.UNKNOWN
        if isinstance(return_t, ir.PointerType):
            return ValueCategory.LVALUE
        return ValueCategory.RVALUE

    raise SemanticError(f"Unknown expression category: {type(expr).__name__}")


def require_lvalue(expr: Expression_Node, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> None:
    category = classify_expression(expr, func_table, current_scope, type_table)
    if category == ValueCategory.UNKNOWN:
        raise SemanticError("Unknown value category")
    if category == ValueCategory.RVALUE:
        raise SemanticError("Attempted to assign to an rvalue")


# ============================================================
# Types, scopes, identifiers
# ============================================================
def validate_type_node(node: Type_Node, types: TypeTable, allow_void: bool = False, self_name: str | None = None) -> None:
    if not isinstance(node.typename, str):
        raise SemanticError("typename was not a str")
    if node.typename == "":
        raise SemanticError("typename was empty")

    if node.typename == "void":
        if not allow_void:
            raise SemanticError('typename was "void"')
    elif node.typename not in types and node.typename != self_name:
        raise SemanticError(f"type `{node.typename}` has not been declared")

    for flag in ("inline", "static", "mut", "const", "reference"):
        if not isinstance(getattr(node, flag), bool):
            raise SemanticError(f"{flag} was not bool")

    if node.mut and node.const:
        raise SemanticError("const and mut are mutually exclusive")

    if node.array_size is not None:
        if type(node.array_size) is not int:
            raise SemanticError("array_size was not int or None")
        if node.reference:
            raise SemanticError("array and reference types are mutually exclusive")
        if node.array_size <= 0:
            raise SemanticError("array types must have 1 or more elements")


def validate_scope_node(node: Scope_Node) -> None:
    if not isinstance(node.variables, SymbolTable):
        raise SemanticError("variables was not a SymbolTable")

    for name, t in node.variables.items():
        if not isinstance(t, ir.Type):
            raise SemanticError(f"symbol `{name}` was not mapped to an ir.Type")

    if not isinstance(node.debug_name, str):
        raise SemanticError("debug_name was not a str")

    if not isinstance(node.parent, (Scope_Node, type(None))):
        raise SemanticError("parent was not Scope_Node or None")


def validate_identifier(scope: Scope_Node, types: TypeTable, symbol_id: str, type_node: Type_Node) -> None:
    """Checks a *declared* name and registers it in `scope`."""
    if symbol_id is None:
        raise SemanticError("Identifier name was None")
    if symbol_id == "":
        raise SemanticError("Identifier name was empty")

    validate_type_node(type_node, types)  # also rejects `void`

    # Identifiers only come from declarations, so they never need to already
    # exist; they do need to be unique within *this* scope (shadowing is fine).
    if scope.find(symbol_id) is not None:
        raise SemanticError(f"Identifier `{symbol_id}` was declared more than once in this scope")

    scope.variables[symbol_id] = types.qualified_ir_type(type_node)


def validate_declaration(node: Declaration_Node, func_table: FunctionTable, current_scope: Scope_Node, type_table: TypeTable) -> None:

    validate_type_node(node.type, types)
    var_t = types.qualified_ir_type(node.type)

    init = node.initializer.expression if node.initializer is not None else None
    if init is not None:
        # validate the initializer *before* the name exists, so `i64 x = x` fails
        init_t = validate_expression(init, func_table, type_table, current_scope)

        if node.type.reference:
            expected = var_t.pointee
            if classify_expression(init, func_table, type_table, current_scope) != ValueCategory.LVALUE:
                raise SemanticError(f"reference `{node.id}` must be bound to an lvalue")
        else:
            expected = var_t

        if not is_convertible_to(init_t, expected):
            raise SemanticError(f"cannot initialize `{node.id}` of type {var_t} from {init_t}")

    validate_identifier(current_scope, types, node.id, node.type)


# ============================================================
# Structs
# ============================================================
def validate_structure_member(types: TypeTable, node: StructMember_Node, owner: str) -> None:
    validate_type_node(node.type, types, self_name=owner)

    if node.type.typename == owner and not node.type.reference:
        raise SemanticError(
            f"struct `{owner}`: member `{node.id.name}` contains the struct by value; use `{owner}&`"
        )


def validate_structure_definition(types: TypeTable, node: StructDefinition) -> None:
    # For now, don't worry about node.decorators, node.virtual.
    if not isinstance(node.name, (Identifier_Node, str)):
        raise SemanticError("node.name was not an Identifier_Node")

    name = node.name.name
    if name in types:
        raise SemanticError(f"struct `{name}` was already defined")

    seen: set[str] = set()
    for member in node.members:
        member_name = member.id.name
        if member_name in seen:
            raise SemanticError(f"struct `{name}`: duplicate member `{member_name}`")
        seen.add(member_name)
        validate_structure_member(types, member, owner=name)

    # registers the type (and its member table) in `types`
    types.declare_struct(node)


# ============================================================
# Expressions: each validator returns the expression's ir.Type
# ============================================================
def validate_varref(scope: Scope_Node, node: VarRef_Node) -> None:
    if not isinstance(node.name, str):
        raise SemanticError("node.name was not a str")
    if node.name == "":
        raise SemanticError("Identifier name was empty")

    # we are using it, so it has to exist in the symbol table
    if scope.find_recursive(node.name) is None:
        raise SemanticError(f"symbol `{node.name}` was not declared")



def validate_literal_node(node: Literal_Node) -> None:
    if node.value is None:
        raise SemanticError("Literal_Node held no value")
    if not isinstance(node.value, (str, int, float, bool)):
        raise SemanticError("Literal_Node held invalid value type")


def validate_unary_expression(node: UnaryExpression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    if not isinstance(node.operand, Expression_Node):
        raise SemanticError("Unary operand was not an expression")
    validate_expression(node.operand, func_table, type_table, current_scope)
    return node.ir_type(func_table,current_scope, type_table)  # checks the operator against the operand type


def validate_binary_expression(node: BinaryExpression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    if not isinstance(node.left, Expression_Node):
        raise SemanticError("left was not an Expression_Node")
    if not isinstance(node.right, Expression_Node):
        raise SemanticError("right was not an Expression_Node")

    validate_expression(node.left, func_table, type_table, current_scope)
    validate_expression(node.right, func_table, type_table, current_scope)

    if node.operator in ASSIGN_OPS:
        require_lvalue(node.left, func_table, type_table, current_scope)

    return node.ir_type(func_table,current_scope, type_table)  # checks operand types and computes the result


def validate_assign_expression(node: AssignExpression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    if not isinstance(node.target, Expression_Node):
        raise SemanticError("target was not an Expression_Node")
    if not isinstance(node.value, Expression_Node):
        raise SemanticError("value was not an Expression_Node")

    validate_expression(node.target, func_table, type_table, current_scope)
    validate_expression(node.value, func_table, type_table, current_scope)
    require_lvalue(node.target, func_table, current_scope, type_table)
    

    # An assignment obeys the same typing rules as the binary assignment
    # operators, so reuse them rather than duplicating the checks.
    BinaryExpression_Node(node.operator, node.target, node.value).ir_type(func_table,current_scope, type_table)
    return node.ir_type(func_table,current_scope, type_table)


def validate_member_access(node: MemberAccess_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    if not isinstance(node.target, Expression_Node):
        raise SemanticError("target was not an expression")
    validate_expression(node.target, func_table, type_table, current_scope)
    return node.ir_type(func_table,current_scope, type_table)  # raises if the type has no such member


def validate_index_expression(node: IndexExpression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    target_t = validate_expression(node.target, func_table, type_table, current_scope)
    index_t = validate_expression(node.index, func_table, type_table, current_scope)

    if not is_int(index_t):
        raise SemanticError(f"array index must be an integer, got {index_t}")

    # constant indices into arrays can be bounds-checked right now
    if (isinstance(node.index, Literal_Node) and isinstance(target_t, ir.ArrayType)
            and not 0 <= node.index.value < target_t.count):
        raise SemanticError(f"index {node.index.value} is out of bounds for {target_t}")

    return node.ir_type(func_table,current_scope, type_table)  # raises if the target can't be indexed


def validate_func_call(node: FuncCall_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    # The callee is a function name, not a variable, so it is *not* run
    # through validate_varref.
    for arg in node.args.args:
        validate_expression(arg, func_table, type_table, current_scope)
    return node.ir_type(func_table,current_scope, type_table)  # resolves the overload; raises if none (or several) match


def validate_expression(node: Expression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node) -> ir.Type:
    match node:
        case Literal_Node():
            validate_literal_node(node)
            return node.ir_type(func_table,current_scope, type_table)
        case VarRef_Node():
            validate_varref(current_scope, node)
            return node.ir_type(func_table,current_scope, type_table)
        case UnaryExpression_Node():
            return validate_unary_expression(node, func_table, type_table, current_scope)
        case BinaryExpression_Node():
            return validate_binary_expression(node, func_table, type_table, current_scope)
        case AssignExpression_Node():
            return validate_assign_expression(node, func_table, type_table, current_scope)
        case MemberAccess_Node():
            return validate_member_access(node, func_table, type_table, current_scope)
        case IndexExpression_Node():
            return validate_index_expression(node, func_table, type_table, current_scope)
        case FuncCall_Node():
            return validate_func_call(node, func_table, type_table, current_scope)
        case CastExpression_Node():
            return validate_cast_expression(node, func_table, type_table, current_scope)
        case _:
            raise SemanticError(f"Unknown expression node: {type(node).__name__}")
    if not isinstance(t, ir.Type):
        # e.g. a node whose ir_type() fell through to the base-class stub
        raise SemanticError(f"{type(node).__name__}.ir_type() returned {t!r}, expected an ir.Type")
    return t

# ============================================================
# Statements
# ============================================================
def validate_condition(expr: Expression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node, what: str) -> None:
    t = validate_expression(expr, func_table, type_table, current_scope)
    if not is_truthy(t):
        raise SemanticError(f"`{what}` condition must be a bool or integer, got {t}")


def validate_block(node: StatementBlock_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, loop_depth: int, return_t: ir.Type, return_ref_t: bool) -> None:
    """Validates a block in a fresh child scope (or in `scope`, e.g. a function's parameter scope).

    The analyzer owns scoping, so node.parent is ignored; the scope it creates
    is stored on node.scope for later passes.
    """
    if not isinstance(node.statements, list):
        raise SemanticError("block statements was not a list")

    if current_scope is None:
        current_scope = Scope_Node("block", current_scope)
    node.current_scope = current_scope

    inner = SemanticAnalysisContext(current_scope, type_table, None, None)

    #inner = child_ctx(ctx, current_scope=scope)
    for stmt in node.statements:
        validate_statement(stmt, func_table, type_table, current_scope, loop_depth, return_t, return_ref_t)


def validate_if_statement(node: IfStatement_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, loop_depth: int, return_t: ir.Type, return_ref_t: bool) -> None:
    scope = Scope_Node("if", current_scope)
    validate_condition(node.condition, func_table, type_table, scope, "if")
    validate_statement(node.then_block, func_table, type_table, scope, loop_depth + 1, return_t, return_ref_t)
    if node.else_clause is not None:  # a block, or another `if` for `else if`
        validate_statement(node.else_clause, func_table, type_table, scope, loop_depth, return_t, return_ref_t)


def validate_while_statement(node: WhileStatement_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, loop_depth: int, return_t: ir.Type, return_ref_t: bool) -> None:
    scope = Scope_Node("while", current_scope)
    validate_condition(node.condition, func_table, type_table, scope, "while")
    validate_statement(node.body, func_table, type_table, scope, loop_depth + 1, return_t, return_ref_t)
    node.locals = getattr(node.body, "scope", None)  # forwarding link to the body's scope


def validate_for_statement(node: ForStatement_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, loop_depth: int, return_t: ir.Type, return_ref_t: bool) -> None:
    # the loop header gets its own scope, so `i` in `for (i64 i = 0; ...)` doesn't leak
    scope = Scope_Node("for", current_scope)
    #fctx = child_ctx(ctx, current_scope=scope)
    

    init = node.init.init if node.init is not None else None
    if isinstance(init, Declaration_Node):
        validate_declaration(init, func_table, type_table, scope)
    elif init is not None:
        validate_expression(init, func_table, type_table, scope)

    cond = node.condition.cond if node.condition is not None else None
    if cond is not None:
        validate_condition(cond, func_table, type_table, scope, "for")

    if node.step is not None and node.step.step is not None:
        validate_statement(node.step.step, func_table, type_table, scope, loop_depth, return_t, return_ref_t)

    validate_statement(node.body, func_table, type_table, scope, loop_depth, return_t, return_ref_t)


def validate_return_statement(node: ReturnStatement_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, return_t: ir.Type, return_ref_t: bool) -> None:
    
    if return_t is None:
        raise SemanticError("`return` outside of a function")

    if node.value is None:
        if return_t != ir.VoidType():
            raise SemanticError(f"function must return a value of type {return_t}")
        return

    if return_t == ir.VoidType():
        raise SemanticError("void function cannot return a value")

    value_t = validate_expression(node.value, func_table, type_table, current_scope)
    if return_ref_t:
        expected = return_t.pointee
        if classify_expression(node.value, func_table, current_scope, type_table) != ValueCategory.LVALUE:
            raise SemanticError("a function returning a reference must return an lvalue")
    else:
        expected = return_t

    if not is_convertible_to(value_t, expected):
        raise SemanticError(f"cannot return {value_t} from a function returning {return_t}")


def validate_statement(node: Statement_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, loop_depth: int, return_t: ir.Type, return_ref_t: bool) -> None:
    match node:
        case Declaration_Node():
            validate_declaration(node, func_table, current_scope, type_table)
        case ExpressionStatement_Node():
            validate_expression(node.expression, func_table, type_table, current_scope)
        case StatementBlock_Node():
            validate_block(node, func_table, type_table, current_scope, loop_depth, return_t, return_ref_t)
        case IfStatement_Node():
            validate_if_statement(node, func_table, type_table, current_scope, loop_depth, return_t, return_ref_t)
        case WhileStatement_Node():
            validate_while_statement(node, func_table, type_table, current_scope,  loop_depth + 1, return_t, return_ref_t)
        case ForStatement_Node():
            validate_for_statement(node, func_table, type_table, current_scope, loop_depth + 1, return_t, return_ref_t)
        case ReturnStatement_Node():
            validate_return_statement(node, func_table, type_table, current_scope, return_t, return_ref_t)
        case BreakStatement_Node():
            if loop_depth == 0:
                raise SemanticError("`break` outside of a loop")
        case ContinueStatement_Node():
            if loop_depth == 0:
                raise SemanticError("`continue` outside of a loop")
        case AssignExpression_Node():
            validate_assign_expression(node, func_table, type_table, current_scope)
            
        case _:
            raise SemanticError(f"Unknown statement node: {type(node).__name__}")


def always_returns(node: Statement_Node | None) -> bool:
    """Conservative check that every path through the node hits a return."""
    match node:
        case ReturnStatement_Node():
            return True
        case StatementBlock_Node():
            return any(always_returns(s) for s in node.statements)
        case IfStatement_Node():
            return (node.else_clause is not None
                    and always_returns(node.then_block)
                    and always_returns(node.else_clause))
        case _:
            return False  # loops may run zero times


# ============================================================
# Functions and programs
# ============================================================
def declare_function(node: FunctionDefinition_Node, types: TypeTable, functions: FunctionTable, module: ir.Module) -> None:
    """Validates a signature and registers it, so calls can see defined functions later."""
    validate_type_node(node.return_type, types, allow_void=True)

    seen: set[str] = set()
    for param in node.parameters:
        validate_type_node(param.type, types)
        param_name = param.name.name
        if param_name in seen:
            raise SemanticError(f"function `{node.name.name}`: duplicate parameter `{param_name}`")
        seen.add(param_name)

    name = node.name.name
    sig = func_signature(node.name.name, [parameter.name for parameter in node.parameters])#, types)
    # check before creating the ir.Function: llvmlite rejects duplicate global names
    if functions.has_signature(name, sig):
        raise SemanticError(f"function `{sig}` was already defined")

    fn_type = ir.FunctionType(types.qualified_ir_type(node.return_type), [types.qualified_ir_type(p.type) for p in node.parameters])
    # the signature doubles as the LLVM symbol name, which keeps overloads distinct
    functions.declare(name, sig, ir.Function(module, fn_type, name=sig))


def declare_builtin(functions: FunctionTable, module: ir.Module, name: str, return_type: ir.Type, param_types: list[ir.Type]) -> None:
    """Registers a function that has no body in the program (e.g. `print`)."""
    sig = func_signature(name, param_types)
    if functions.has_signature(name, sig):
        raise SemanticError(f"builtin `{sig}` was already defined")
    fn_type = ir.FunctionType(return_type, param_types)
    functions.declare(name, sig, ir.Function(module, fn_type, name=sig))

def validate_cast_expression(node: CastExpression_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None = None) -> ir.Type:
    """currently does NO validation"""
    if node.new_type not in type_table:
        raise SemanticError(f"type `{node.new_type}` does not exist")
    if not is_convertible_to(node.target.ir_type(func_table, current_scope, type_table), node.ir_type(func_table, current_scope, type_table)):
        raise SemanticError(f"type `{node.target.ir_type(func_table, current_scope, type_table)}` is not convertable to type `{type_table[node.new_type]}`")
    
    return node.ir_type(func_table, current_scope, type_table)
    


def validate_function(node: FunctionDefinition_Node, func_table: FunctionTable, type_table: TypeTable, current_scope: Scope_Node | None, loop_depth: int, return_t: ir.Type, return_ref_t: bool) -> None:
    if node.body is None:  # declaration only
        return

    current_scope = current_scope

    assert isinstance(type_table, TypeTable), f"type_table was a {type(type_table).__name__}, not a TypeTable"
    assert isinstance(current_scope, Scope_Node), "current_scope was not a ScopeNode"
    

    name = node.name.name

    # parameters and the body's top-level locals share one scope, so a local
    # can't silently redeclare a parameter
    scope = Scope_Node(name, current_scope)


    for param in node.parameters:
        validate_identifier(scope, type_table, param.name.name, param.type)
    

    return_t = type_table.qualified_ir_type(node.return_type)


    validate_block(node.body, func_table, type_table, scope, loop_depth, return_t, return_ref_t)

    if return_t != ir.VoidType() and not always_returns(node.body):
        raise SemanticError(f"function `{name}`: not all code paths return a value")


@dataclass
class ProgramAnalysisState:
    types: TypeTable
    functions: FunctionTable
    module: ir.Module          # holds the declared ir.Functions, ready for codegen
    global_scope: Scope_Node






class SemanticValidationResult:
    type: str | None = None
    message: str = ""
    parse_tree: ParseTree | None = None
    AST: Tree | None = None

    def __init__(self, parse_tree: ParseTree|None = None, AST: Tree|None = None, exception_t: type = None, message: str = None):

        if exception_t is not None:
            self.type = exception_t.__repr__()
            self.message = ""
            self.parse_tree = parse_tree
            self.AST = AST


    def __bool__(self):
        return self.type is not None










def validate_program(program: Program_Node, types: TypeTable, functions: FunctionTable, global_scope: Scope_Node, module: ir.Module) -> None:

    
    if not isinstance(program, Program_Node):
        raise SemanticError(f"expected a Program_Node, got {type(program).__name__}")

    types = types if types is not None else TypeTable()
    functions = functions if functions is not None else FunctionTable()
    


    structs: list[StructDefinition] = []
    funcs: list[FunctionDefinition_Node] = []
    decls: list[Declaration_Node] = []
    for entry in program.entries:
        match entry:
            case StructDefinition():
                structs.append(entry)
            case FunctionDefinition_Node():
                funcs.append(entry)
            case Declaration_Node():
                decls.append(entry)
            case _:
                raise SemanticError(f"Unexpected top-level node: {type(entry).__name__}")

    for s in structs:
        validate_structure_definition(types, s)
    for f in funcs:
        declare_function(f, types, functions, module)
    for d in decls:
        validate_declaration(d, functions, global_scope, types)
    for f in funcs:
        validate_function(f, functions, types, global_scope, 0, f.return_type.ir_type(functions, global_scope, types), f.return_type.reference)

    program.globals = global_scope



from config import POSITIVES, NEGATIVES, SPLITTER, GRAMMAR_PATH
from frontend import create_parser, get_blocks, print_block
from ESLTranslator import ESLTransformer
from lark import ParseTree, Tree 


def validate(src: str,parser: Lark, transformer: Transformer, functions: FunctionTable, types: TypeTable, name: str = "program") -> SemanticValidationResult:
    try:
        globals = Scope_Node("globals", None)
        parse_tree = parser.parse(src)
        AST = transformer.transform(parse_tree)
        module = ir.Module(name=name, context=types.context)
        validate_program(AST, types, functions, globals, module)
        return SemanticValidationResult(parse_tree, AST, None, f"globals: {globals}\n\n\nfunctions: {functions}\n\n\nmodule: {module}")
    except Exception as e:
        return SemanticValidationResult(None, None, e, e.args)


if __name__ == "__main__":
    # get the test code blocks
    blocks = get_blocks(POSITIVES, [], SPLITTER)

    # create the parser and AST builder
    parser = create_parser(GRAMMAR_PATH)
    transformer = ESLTransformer()

    # the standard library
    default_functions = FunctionTable()
    default_types = TypeTable(primitive_types)

    # void print(i32 value);
    declare_builtin(
        default_functions,
        ir.Module(name="program", context=default_types),
        "print",
        ir.VoidType(),
        [ir.IntType(32)]
    )

    # void print(char* pStr);
    declare_builtin(
            default_functions,
            ir.Module(name="program", context=default_types),
            "print",
            ir.VoidType(),
            [ir.IntType(8).as_pointer()]
        )

    for block in blocks:

        src = block.text
        should_pass = block.pass_expected

        parse_tree = parser.parse(block.text)
        AST = transformer.transform(parse_tree)
        tokens = parser.lex(src)

        print_block(src, tokens, parse_tree, AST, should_pass, True, "")
        functions = default_functions.clone()
        types = default_types.clone()

        analysis = validate(block.text, parser, transformer, functions, types)

        if(analysis):
            print(analysis.message)



