import ast
from collections.abc import Callable, Sequence
from lark import Transformer, Tree, Token # type: ignore[import-not-found]
from dataclasses import fields, is_dataclass
from ast_nodes import *
from typing import TypeVar, cast
from utilities import pretty_ast


# debugging
class ESLSemanticError(Exception):
    """A well-formed parse that violates a language rule (expected rejection)."""




QUALIFIERS = {
    "static": (StaticTag_Node, "static"),
    "inline": (InlineTag_Node, "inline"),
    "const":  (ConstTag_Node,  "const"),
    "mut":    (MutTag_Node,    "mut"),
}
TAG_FIELD = {cls: field for cls, field in QUALIFIERS.values()}



T = TypeVar("T")

def find_node(
    items: Sequence[object],
    cls: type[T],
    default: T | None = None,
) -> T | None:
    return next((item for item in items if isinstance(item, cls)), default)


def require_node(items: Sequence[object], cls: type[T]) -> T:
    result = find_node(items, cls)
    if result is None:
        raise ESLSemanticError(f"expected {cls.__name__}")
    return result


def require_string(value: object) -> str:
    if not isinstance(value, str):
        raise ESLSemanticError(f"expected string, got {type(value).__name__}")
    return value


def require_expression(value: object) -> Expression_Node:
    if not isinstance(value, Expression_Node):
        raise ESLSemanticError(f"expected expression, got {type(value).__name__}")
    return value

def binop_functor(
    op: str,
) -> Callable[[list[Expression_Node]], BinaryExpression_Node]:

    def handler(items: list[Expression_Node]) -> BinaryExpression_Node:
        return BinaryExpression_Node(op, items[0], items[1])

    return handler


def unop_functor(
    op: str,
) -> Callable[[list[Expression_Node]], UnaryExpression_Node]:

    def handler(items: list[Expression_Node]) -> UnaryExpression_Node:
        return UnaryExpression_Node(op, items[0])

    return handler


def ident_flatten(x: Identifier_Node | str) -> Identifier_Node:
    return x if isinstance(x, Identifier_Node) else Identifier_Node(x)



class ESLTransformer(Transformer):

    # ========================================================
    # Terminals
    # ========================================================

    def NAME(self, token: Token) -> str:
        return str(token)

    def DECIMAL_INT(self, token: Token) -> int:
        return int(token)

    def HEXADECIMAL_INT(self, token: Token) -> int:
        return int(token, 16)

    def DECIMAL_FLOAT(self, token: Token) -> float:
        return float(token)

    def STRING(self, token: Token) -> str:
        return ast.literal_eval(str(token))

    # ========================================================
    # Names
    # ========================================================

    def identifier(self, items: list[object]) -> Identifier_Node:
        return Identifier_Node(require_string(items[0]))

    def var_ref(self, items: list[object]) -> VarRef_Node:
        return VarRef_Node(require_string(items[0]))

    def struct_name(self, items: list[object]) -> Identifier_Node:
        return Identifier_Node(require_string(items[0]))

    def function_name(self, items: list[object]) -> Identifier_Node:
        return Identifier_Node(require_string(items[0]))

    def argument_name(self, items: list[object]) -> Identifier_Node:
        return Identifier_Node(require_string(items[0]))

    def typename(self, items: list[object]) -> str:
        return require_string(items[0])

    # ========================================================
    # Literals
    # ========================================================

    def string_literal(self, items: list[object]) -> Literal_Node:
        return Literal_Node(items[0])

    def number_literal(self, items: list[object]) -> Literal_Node:
        return Literal_Node(items[0])

    # ========================================================
    # Type Nodes
    # ========================================================

    def reference(self, _: list[object]) -> ReferenceFlag_Node:
        return ReferenceFlag_Node()

    def array_size(self, items: list[object]) -> ArraySpan_Node:
        return ArraySpan_Node(items[0])

    def type_suffix(self, items: list[object]) -> object:
        return items[0]

    def assign_op(self, items: list[object]) -> object:
        return items[0]

    def type_qualifier(self, items: list[object]) -> object:
        name = items[0].data if isinstance(items[0], Token) else str(items[0])

        try:
            return QUALIFIERS[name][0]()
        except KeyError:
            raise ESLSemanticError(
                f"unknown type qualifier `{name}`"
            ) from None

    def virtual_tag(self, _: list[object]) -> VirtualTag_Node:
        return VirtualTag_Node()

    def qualified_type(self, items: list[object]) -> Type_Node:
        result = Type_Node()

        for item in items:
            match item:
                case StaticTag_Node():
                    if result.static:
                        raise ESLSemanticError(
                            "`static` was used more than once"
                        )
                    result.static = True

                case InlineTag_Node():
                    if result.inline:
                        raise ESLSemanticError(
                            "`inline` was used more than once"
                        )
                    result.inline = True

                case ConstTag_Node():
                    if result.const:
                        raise ESLSemanticError(
                            "`const` was used more than once"
                        )
                    result.const = True

                case MutTag_Node():
                    if result.mut:
                        raise ESLSemanticError(
                            "`mut` was used more than once"
                        )
                    result.mut = True

                case VirtualTag_Node():
                    raise ESLSemanticError(
                        "unexpected virtual tag in qualified type"
                    )

                case ReferenceFlag_Node():
                    if result.reference or result.array_size is not None:
                        raise ESLSemanticError(
                            "invalid or duplicate type suffix"
                        )
                    result.reference = True

                case ArraySpan_Node():
                    if result.reference or result.array_size is not None:
                        raise ESLSemanticError(
                            "invalid or duplicate type suffix"
                        )
                    result.array_size = item.size

                case TypeSuffix_Node():
                    raise ESLSemanticError(
                        "unsupported type suffix"
                    )

                case str():
                    result.typename = item
                case None: # this is fine because type suffix is optional
                    pass
                case _:
                    raise ESLSemanticError(
                        f"unexpected type component: {item!r}. Items: {items}"
                    )

        if result.const and result.mut:
            raise ESLSemanticError(
                "`const` and `mut` are mutually exclusive"
            )

        return result

    def return_type(self, items: list[object]) -> Type_Node:
        return require_node(items, Type_Node)

    # ========================================================
    # Expressions
    # ========================================================

    add = binop_functor("+")
    subtract = binop_functor("-")
    multiply = binop_functor("*")
    divide = binop_functor("/")
    modulo = binop_functor("%")

    left_shift = binop_functor("<<")
    right_shift = binop_functor(">>")

    less = binop_functor("<")
    less_equal = binop_functor("<=")
    greater = binop_functor(">")
    greater_equal = binop_functor(">=")

    equal = binop_functor("==")
    not_equal = binop_functor("!=")

    bitwise_and = binop_functor("&")
    bitwise_xor = binop_functor("^")
    bitwise_or = binop_functor("|")

    logical_and = binop_functor("&&")
    logical_or = binop_functor("||")

    positive = unop_functor("+")
    negate = unop_functor("-")
    logical_not = unop_functor("!")
    bitwise_not = unop_functor("~")

    def assign(self, items: list[object]) -> AssignExpression_Node:
        if len(items) != 3:
            raise ESLSemanticError("invalid assignment")

        target = require_expression(items[0])
        op = str(items[1])
        value = require_expression(items[2])

        return AssignExpression_Node(op, target, value)

    def member(self, items: list[object]) -> MemberAccess_Node:
        return MemberAccess_Node(items[0], items[1])

    def array_access(self, items: list[object]) -> object:
        return items[0]

    def index(self, items: list[object]) -> IndexExpression_Node:
        return IndexExpression_Node(items[0], items[1])

    def argument_list(self, items: list[object]) -> ArgumentList_Node:
        return ArgumentList_Node(
            [require_expression(item) for item in items]
        )

    def call(self, items: list[object]) -> FuncCall_Node:
        if not items or not isinstance(items[0], VarRef_Node):
            raise ESLSemanticError("invalid function call target")

        args = (
            items[1]
            if len(items) > 1
            else ArgumentList_Node()
        )

        if not isinstance(args, ArgumentList_Node):
            raise ESLSemanticError("invalid function arguments")

        return FuncCall_Node(items[0].name, args)

    # ========================================================
    # Declarations
    # ========================================================

    def initializer(self, items: list[object]) -> Initializer_Node:
        return Initializer_Node(items[0])

    @staticmethod
    def split_decl(
        items: Sequence[object],
    ) -> tuple[Type_Node, str, Initializer_Node]:

        typename = find_node(items, Type_Node, Type_Node())
        identifier = find_node(items, Identifier_Node)
        initializer = find_node(
            items,
            Initializer_Node,
            Initializer_Node(None),
        )

        return (
            cast(Type_Node, typename),
            identifier.name if identifier is not None else "",
            cast(Initializer_Node, initializer),
        )

    def declaration(self, items: list[object]) -> Declaration_Node:
        return Declaration_Node(*self.split_decl(items))

    def struct_member(self, items: list[object]) -> StructMember_Node:
        return StructMember_Node(*self.split_decl(items))

    # ========================================================
    # Decorators
    # ========================================================

    def decorator_type(self, items: list[object]) -> DecoratorType_Node:
        return DecoratorType_Node(items[0])

    def decorator_value(self, items: list[object]) -> DecoratorValue_Node:
        return DecoratorValue_Node(items[0])

    def decorator_arguments(
        self,
        items: list[object],
    ) -> ArgumentList_Node:
        return (
            items[0]
            if items and isinstance(items[0], ArgumentList_Node)
            else ArgumentList_Node()
        )

    def decorator(self, items: list[object]) -> Decorator_Node:
        decorator_type = require_node(items, DecoratorType_Node)

        args = find_node(items, ArgumentList_Node)
        if args is None:
            args = find_node(items, DecoratorValue_Node)

        return Decorator_Node(decorator_type.name, args)

    def decorators(self, items: list[object]) -> DecoratorList:
        return DecoratorList(items)

    # ========================================================
    # Statements
    # ========================================================

    def expression_statement(
        self,
        items: list[object],
    ) -> ExpressionStatement_Node:
        return ExpressionStatement_Node(require_expression(items[0]))

    def statement(self, items: list[object]) -> object:
        if len(items) != 1:
            raise ESLSemanticError("invalid statement")
        return items[0]

    def block(self, items: list[object]) -> StatementBlock_Node:
        return StatementBlock_Node(
            list(items),
            None,
            scope=Scope_Node({}, "block", None),
        )

    def else_clause(self, items: list[object]) -> object:
        return items[0]

    def if_statement(self, items: list[object]) -> IfStatement_Node:
        cond = items[0]
        then_block = items[1]

        else_clause = (
            items[2]
            if len(items) > 2 and items[2] is not None
            else StatementBlock_Node([], None)
        )

        return IfStatement_Node(cond, then_block, else_clause)

    def while_statement(self, items: list[object]) -> WhileStatement_Node:
        return WhileStatement_Node(
            items[0],
            items[1],
            Scope_Node({}, "while"),
        )

    def for_init(self, items: list[object]) -> ForInitializer_Node:
        return ForInitializer_Node(items[0])

    def for_cond(self, items: list[object]) -> ForConditional_Node:
        return ForConditional_Node(items[0])

    def for_step(self, items: list[object]) -> ForStep_Node:
        return ForStep_Node(items[0])

    def for_statement(self, items: list[object]) -> ForStatement_Node:
        init = find_node(
            items,
            ForInitializer_Node,
            ForInitializer_Node(None),
        )

        condition = find_node(
            items,
            ForConditional_Node,
            ForConditional_Node(None),
        )

        step = find_node(
            items,
            ForStep_Node,
            ForStep_Node(None),
        )

        body = find_node(items, StatementBlock_Node)

        if body is None:
            body = StatementBlock_Node([], None)

        body.scope.debug_name = "for_body"

        return ForStatement_Node(init, condition, step, body)

    def continue_statement(
        self,
        _: list[object],
    ) -> ContinueStatement_Node:
        return ContinueStatement_Node()

    def break_statement(
        self,
        _: list[object],
    ) -> BreakStatement_Node:
        return BreakStatement_Node()

    def return_statement(
        self,
        items: list[object],
    ) -> ReturnStatement_Node:
        return ReturnStatement_Node(
            items[0] if items else None
        )

    # ========================================================
    # Top level
    # ========================================================

    def parameter(self, items: list[object]) -> object:
        return items[0]

    def argument_declaration(
        self,
        items: list[object],
    ) -> Parameter_Node:

        if len(items) != 2:
            raise ESLSemanticError("invalid parameter declaration")

        type_ = require_node(items, Type_Node)
        name = next(
            (
                item for item in items
                if isinstance(item, (Identifier_Node, str))
                and not isinstance(item, Type_Node)
            ),
            None,
        )

        if name is None:
            raise ESLSemanticError("missing parameter name")

        return Parameter_Node(type_, ident_flatten(name))

    def parameter_list(self, items: list[object]) -> ParameterList_Node:
        return ParameterList_Node(items)

    def function_definition(
        self,
        items: list[object],
    ) -> FunctionDefinition_Node:

        decorators = next(
            (
                i.decorators
                for i in items
                if isinstance(i, DecoratorList)
            ),
            [],
        )

        params = next(
            (
                i.parameters
                for i in items
                if isinstance(i, ParameterList_Node)
            ),
            [],
        )

        return_type = require_node(items, Type_Node)
        body = require_node(items, StatementBlock_Node)

        name = next(
            (
                i for i in items
                if isinstance(i, (Identifier_Node, str))
            ),
            None,
        )

        if name is None:
            raise ESLSemanticError("missing function name")

        body.scope.debug_name = f"fn {name}"

        return FunctionDefinition_Node(
            return_type,
            ident_flatten(name),
            list(params),
            body,
            list(decorators),
        )

    def struct_definition(self, items: list[object]) -> StructDefinition:
        name = require_node(items, Identifier_Node)

        return StructDefinition(
            name=name,
            members=[
                i for i in items
                if isinstance(i, StructMember_Node)
            ],
            virtual=any(
                isinstance(i, VirtualTag_Node)
                for i in items
            ),
            decorators=list(
                next(
                    (
                        i for i in items
                        if isinstance(i, DecoratorList)
                    ),
                    [],
                )
            ),
        )

    def entry(self, items: list[object]) -> object:
        return items[0]

    def start(self, items: list[object]) -> Program_Node:
        return Program_Node(
            list(items),
            globals=Scope_Node({}, "globals", None),
        )
