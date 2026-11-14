"""
    Defines AST Nodes for Entity Query Language
"""
from __future__ import annotations   # lets annotations reference classes defined later
from typing import Any

from dataclasses import dataclass, field, replace
from abc import abstractmethod


class SemanticError(Exception):
    ''' Semantic analysis error. '''

# ============================================================
# Roots
# ============================================================
@dataclass
class AST_Node:
    # kw_only so subclasses can still have required fields (Python 3.10+)
    line: int | None = field(default=None, kw_only=True, repr=False)
    column: int | None = field(default=None, kw_only=True, repr=False)


class Expression_Node(AST_Node):
    """Anything that evaluates to a value."""
    @abstractmethod
    def typename(self: Expression_Node, **context: dict[str, Any]) -> str:
        """ Gets the type of this expression """

    
class Statement_Node(AST_Node):   """Anything that can appear in a block."""
class TopLevel_Node(AST_Node):    """Anything that can appear at file scope."""
class TypeSuffix_Node(AST_Node):  """&, [N]"""
class Tag_Node(AST_Node):         """Qualifier keywords."""


# ============================================================
# Names
# ============================================================
# NOTE: Only ever used in declarations and struct members!
@dataclass
class Identifier_Node(AST_Node):          # a name being *declared*
    name: str

    def pretty(self) -> str:
        return f'"{self.name}"'

    def typename(self, **context: dict[str, Any]) -> str:
        # Perform symbol-lookup to find the type of this identifier
        assert "current_scope" in context, "VarRef_Node::typename expected current_scope as a keyword argument"
        current_scope = context["current_scope"]

        
        assert isinstance(current_scope, Scope_Node), "VarRef_Node::typename expected current_scope keyword argument to be a Scope_Node"

        return current_scope.find_recursive(self.name)
@dataclass
class VarRef_Node(Expression_Node):        # a name being *used*
    name: str

    def __repr__(self: VarRef_Node) -> str:
        return f'Symbol("{self.name}")'

    def typename(self: VarRef_Node, **context: dict[str, Any]) -> str:
        # Perform symbol-lookup to find the type of this identifier
        assert "current_scope" in context, "VarRef_Node::typename expected current_scope as a keyword argument"
        current_scope = context["current_scope"]

        
        assert isinstance(current_scope, Scope_Node), "VarRef_Node::typename expected current_scope keyword argument to be a Scope_Node"

        return current_scope.find_recursive(self.name)
































# ============================================================
# Types
# ============================================================
@dataclass
class ReferenceFlag_Node(TypeSuffix_Node): pass

@dataclass
class ArraySpan_Node(TypeSuffix_Node):
    size: int

@dataclass
class ConstTag_Node(Tag_Node): pass
@dataclass
class StaticTag_Node(Tag_Node): pass
@dataclass
class MutTag_Node(Tag_Node): pass
@dataclass
class InlineTag_Node(Tag_Node): pass
@dataclass
class VirtualTag_Node(Tag_Node): pass

@dataclass
class Type_Node(AST_Node):
    typename: str = "void"
    inline: bool = False
    static: bool = False
    mut: bool = False
    const: bool = False
    reference: bool = False
    array_size: int | None = None


    def pretty(self) -> str:
        qualifiers = [
            name for name in ("static", "inline", "mut", "const")
            if getattr(self, name)
        ]

        result = " ".join(qualifiers + [self.typename or "???"])

        if self.array_size is not None:
            result += f"[{self.array_size}]"

        if self.reference:
            result += "&"

        return result

    def __repr__(self) -> str:
        return self.pretty()

    # Removes all type qualifications
    def decay_t(self) -> Type_Node:
        return replace(self, inline=False, static=False, mut=False, const=False, reference=False)

    # Get the qualified typename
    def qualified_typename(self) -> str:
        return f"{"static" * self.static} {"inline" * self.inline} {"const" * self.const} {"mut" * self.mut} {self.typename}{"&"*self.reference}{f"[{self.array_size}]" if self.array_size else ""}"




from dataclasses import dataclass
from dataclasses import field

#from typeinfo import *







def get_func_signature(decorators: list['Decorator_Node'], return_type: Type_Node, name: Identifier_Node, parameters: list[Parameter_Node]) -> str:

        result = ""

        if decorators is not None:
            for decorator in decorators:
                result += decorator.pretty() + "\t"

        result += name.name

        result += "("

        for param in parameters:
            result += f"{param.type.typename}, " 
        
        result += ")"

        return result        



            


# ============================================================
# Expressions
# ============================================================
@dataclass
class Literal_Node(Expression_Node):
    value: str | int | float | bool

    def pretty(self) -> str:
        if isinstance(self.value, int):
            return f"{self.value}"
        elif isinstance(self.value, float):
            return f"{self.value}f"
        elif isinstance(self.value, str):
            return f'"{self.value}"'
        elif isinstance(self.value, bool):
            if self.value:
                return "true"
            return "false"
        assert False, "Literal_Node expression has illegal primitive type"
        return "<invalid literal type>"

    def __repr__(self, **kwargs: dict[str, Any]) -> str:
        return self.pretty()


    def typename(self, **kwargs: dict[str, Any]) -> str:
        if isinstance(self.value, int):
            return "i64"
        elif isinstance(self.value, float):
            return "f64"
        elif isinstance(self.value, str):
            return f"char[{len(self.value)}]"
        elif isinstance(self.value, bool):
            return "bool"
        return "void"


# unary expressions invariants:
# -x<int|float> -> typeof(x)
# +x<int|float> -> typeof(x)
# !x -> bool
# ~x -> bool

@dataclass
class UnaryExpression_Node(Expression_Node):
    operator: str
    operand: Expression_Node

    def __repr__(self) -> str:
        return self.operator + self.operand.__repr__()
    def typename(self, **kwargs: dict[str, Any]) -> str:
        if self.operator in ["~", "!"]:
            return "bool"
        return self.operand.typename(**kwargs)





# binary expression invariants:

# x<int|float> = y<int|float> -> void
# logical operators
# x<int|float> || y<int|float> -> bool
# x<int|float> && y<int|float> -> bool
# bitwise operators
# x<int> | y<int> -> int
# x<int> ^ y<int> -> int
# x<int> & y<int> -> int
# comparisons
# x<int|float|bool> == y<int|float|bool> -> bool
# x<int|float|bool> != y<int|float|bool> -> bool
# x<int|float|bool> <= y<int|float|bool> -> bool
# x<int|float|bool> < y<int|float|bool> -> bool
# x<int|float|bool> >= y<int|float|bool> -> bool
# x<int|float|bool> > y<int|float|bool> -> bool
# shifts
# x<int> << y<int>
# x<int> << y<int>
# arithmetic
# x<int|float> + y<int|float> -> typeof(x)
# x<int|float> - y<int|float> -> typeof(x)
# x<int|float> * y<int|float> -> typeof(x)
# x<int|float> / y<int|float> -> typeof(x)
# x<int|float> % y<int|float> -> typeof(x)
# (x<T>) -> typeof(x)

@dataclass
class BinaryExpression_Node(Expression_Node):
    operator: str
    left: Expression_Node
    right: Expression_Node

    def __repr__(self) -> str:
        return f"({self.left} {self.operator} {self.right})" 

    def typename(self, **kwargs: dict[str, Any]) -> str:
        left_type: str = self.left.typename()
        right_type: str = self.left.typename()
        # assignment
        # x<int|float> += y<int|float> -> typeof(x)
        # x<int|float> -= y<int|float> -> typeof(x)
        # x<int|float> *= y<int|float> -> typeof(x)
        # x<int|float> /= y<int|float> -> typeof(x)
        # x<int|float> %= y<int|float> -> typeof(x)
        if self.operator in ["+=", "-=", "*=", "/=", "%="]:
            
            
            if self.left not in ["i64", "f64"]:
                raise SemanticError(f"operator `{self.operator}`: left operand was of type")



@dataclass
class AssignExpression_Node(Expression_Node):
    operator: str                 # "=", "+=", ...
    target: Expression_Node
    value: Expression_Node
    
    def pretty(self) -> str:
        return repr(self.target) + self.operator + repr(self.value)

@dataclass
class MemberAccess_Node(Expression_Node):
    target: Expression_Node
    member: str

    def __repr__(self) -> str:

        if isinstance(self.target, MemberAccess_Node):
            return f"{self.target}.{self.member}"
        elif isinstance(self.target, VarRef_Node):
            return f"{self.target.name}.{self.member}"
        elif isinstance(self.target, FuncCall_Node):
            return f"{self.target.callee}"
        else:
            return "BadMemberAccess"
        assert False
        return ""

@dataclass
class IndexExpression_Node(Expression_Node):
    target: Expression_Node
    index: Expression_Node

@dataclass
class ArgumentList_Node(AST_Node):
    args: list[Expression_Node] = field(default_factory=list)

@dataclass
class FuncCall_Node(Expression_Node):
    callee: Expression_Node            # grammar allows any postfix expr, not just a name
    args: ArgumentList_Node = field(default_factory=ArgumentList_Node)


# ============================================================
# Statements
# ============================================================
@dataclass
class Initializer_Node(AST_Node):
    expression: Expression_Node

    def pretty(self) -> str:
        if self.expression is None:
            return "?"
        elif isinstance(self.expression, Literal_Node):
            return self.expression.pretty()
        else:
            return self.expression.__repr__()

    

@dataclass
class Declaration_Node(Statement_Node, TopLevel_Node):      # legal in blocks and at file scope
    type: Type_Node
    id: str
    initializer: Initializer_Node | None = None

    def pretty(self) -> str:
        if self.initializer:
            return f"{self.type.pretty()} {self.id} = {self.initializer.pretty()}"
        return f"{self.type.pretty()} {self.id}"
        

@dataclass
class ExpressionStatement_Node(Statement_Node):
    expression: Expression_Node



@dataclass
class StatementBlock_Node(Statement_Node):
    statements: list[Statement_Node]
    parent: Scope_Node
    scope: dict[str, None] = field(default_factory=dict)


@dataclass
class ContinueStatement_Node(Statement_Node):
    pass

@dataclass
class BreakStatement_Node(Statement_Node):
    pass


@dataclass
class IfStatement_Node(Statement_Node):
    condition: Expression_Node
    then_block: StatementBlock_Node
    else_clause: StatementBlock_Node



@dataclass
class WhileStatement_Node(Statement_Node):
    condition: Expression_Node
    body: StatementBlock_Node
    locals: Scope_Node | None = None # forwarding link; non-owning reference to the scope of the body block, for semantic analysis



@dataclass
class ForInitializer_Node(AST_Node):
    init: Expression_Node

@dataclass
class ForConditional_Node(AST_Node):
    cond: Expression_Node

@dataclass
class ForStep_Node(AST_Node):
    step: Statement_Node

@dataclass
class ForStatement_Node(Statement_Node):
    init: ForInitializer_Node
    condition: ForConditional_Node
    step: ForStep_Node
    body: StatementBlock_Node


@dataclass
class ReturnStatement_Node(Statement_Node):
    value: Expression_Node | None = None


# ============================================================
# Decorators
# ============================================================
@dataclass # delete maybe
class DecoratorType_Node(AST_Node):
    name: str

@dataclass 
class DecoratorValue_Node(AST_Node):      # @export qsh
    value: str

@dataclass
class Decorator_Node(AST_Node):
    type: str
    args: ArgumentList_Node | DecoratorValue_Node | None = None

    def pretty(self) -> str:
        if isinstance(self.args, DecoratorValue_Node):
            return f"@{self.type} {self.args.value}"
        return f"@{self.type}(...)"

    def __repr__(self) -> str:
        return f"@{self.type}" 


@dataclass
class DecoratorList(AST_Node):
    decorators: list[Decorator_Node]


# ============================================================
# Top-level definitions
# ============================================================
@dataclass
class Parameter_Node(AST_Node):
    type: Type_Node
    name: Identifier_Node

    def pretty(self) -> str:
        return f"{self.type.pretty()} {self.name.name}"

@dataclass
class ParameterList_Node(AST_Node):
    parameters: list[Parameter_Node]

    def pretty(self) -> str:
        result = '('
        for param in self.parameters:
            result += f"{param.type.pretty()} {param.name.name}, "

        return result + ')'



@dataclass
class FunctionDefinition_Node(TopLevel_Node):
    return_type: Type_Node
    name: Identifier_Node
    parameters: list[Parameter_Node]
    body: StatementBlock_Node
    decorators: list[Decorator_Node] = field(default_factory=list)


    


@dataclass
class StructMember_Node(AST_Node):
    type: Type_Node
    id: Identifier_Node
    initializer: Initializer_Node | None = None

    def pretty(self) -> str:
        return f"{self.type.pretty()} {self.id} = {self.initializer.pretty() if self.initializer is not None else "?"}"

@dataclass
class StructDefinition(TopLevel_Node):
    name: Identifier_Node
    members: list[StructMember_Node]
    virtual: bool = False
    decorators: list[Decorator_Node] = field(default_factory=list)

    

        

@dataclass
class Program_Node(AST_Node):
    entries: list[TopLevel_Node] = field(default_factory=list)
    globals: Scope_Node | None = None

    def children(self) -> list[TopLevel_Node]:
        return self.entries



@dataclass
class Scope_Node:
    variables: SymbolTable
    # doesn't have to be unique or set or useful, just for debugging
    debug_name: str
    parent: Scope_Node | None

    def pretty(self) -> str:
        result = f" {self.debug_name}{str(self.variables)}"
        if self.parent is not None:
            result += " -> " + self.parent.pretty()
        return result

    def find_recursive(self, key: str) -> str:
        # Prefer locals over globals
        if key in self.variables:
            return self.variables[key]

        # Try higher-scoped symbols
        if self.parent is not None:
            return self.parent.find_recursive(key)

        return "void"

    def find(self, key: str) -> str:
        if key in self.variables:
            return self.variables[key]
        
        return "void"



# Non-tokens

# Local-scope
class SymbolTable(dict[str, str]):
    """ Maps Identifier_Node -> typename, scope-local """
    pass

