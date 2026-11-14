import ast
from lark import Transformer, Tree
from dataclasses import fields, is_dataclass
from ast_nodes import *

# debugging
from utilities import pretty_ast
class ESLSemanticError(Exception):
    """A well-formed parse that violates a language rule (expected rejection)."""




QUALIFIERS = {
    "static": (StaticTag_Node, "static"),
    "inline": (InlineTag_Node, "inline"),
    "const":  (ConstTag_Node,  "const"),
    "mut":    (MutTag_Node,    "mut"),
}
TAG_FIELD = {cls: field for cls, field in QUALIFIERS.values()}


def binop_functor(op):
    def handler(self, items):
        return BinaryExpression_Node(op, items[0], items[1])
    return handler


def unop_functor(op):
    def handler(self, items):
        return UnaryExpression_Node(op, items[0])
    return handler


def ident_flatten(x):
    """Normalise a declared name that may arrive as str or Identifier_Node."""
    return x if isinstance(x, Identifier_Node) else Identifier_Node(str(x))


class ESLTransformer(Transformer):
    # ========================================================
    # Terminals
    # ========================================================
    def NAME(self, token):             return str(token)
    def DECIMAL_INT(self, token):      return int(token)
    def HEXADECIMAL_INT(self, token):  return int(token, 16)
    def DECIMAL_FLOAT(self, token):    return float(token)
    def STRING(self, token):           return ast.literal_eval(str(token))

    # ========================================================
    # Names
    # ========================================================
    def identifier(self, items):     return Identifier_Node(items[0])   # declared name
    def var_ref(self, items):        return VarRef_Node(items[0])       # used name
    def struct_name(self, items):    return Identifier_Node(items[0])
    def function_name(self, items):  return Identifier_Node(items[0])
    def argument_name(self, items):  return Identifier_Node(items[0])
    def typename(self, items):       return str(items[0])

    # ========================================================
    # Literal_Nodes
    # ========================================================
    def string_literal(self, items):  return Literal_Node(items[0])
    def number_literal(self, items):  return Literal_Node(items[0])
    def literal(self, items):         return items[0]

    # ========================================================
    # Type_Nodes
    # ========================================================
    def reference(self, _):      return ReferenceFlag_Node()
    def array_size(self, items): return ArraySpan_Node(items[0])
    def type_suffix(self, items):
        return items[0]

    @staticmethod
    def find_node(items, cls, default=None):
        return next((item for item in items if isinstance(item, cls)), default)

    def assign_op(self, items):
        return items[0]

    def type_qualifier(self, items):
        name = items[0].data
        try:
            return QUALIFIERS[name][0]()
        except KeyError:
            raise ESLSemanticError(f"unknown type qualifier `{name}`")

    def virtual_tag(self, _):
        return VirtualTag_Node()

    def qualified_type(self, items):
        result = Type_Node()

        for item in items:
            match item:
                case StaticTag_Node():
                    if result.static:
                        raise ESLSemanticError("`static` was used more than once")
                    result.static = True

                case InlineTag_Node():
                    if result.inline:
                        raise ESLSemanticError("`inline` was used more than once")
                    result.inline = True

                case ConstTag_Node():
                    if result.const:
                        raise ESLSemanticError("`const` was used more than once")
                    result.const = True

                case MutTag_Node():
                    if result.mut:
                        raise ESLSemanticError("`mut` was used more than once")
                    result.mut = True

                case VirtualTag_Node():
                    assert False, "this should never happen"
                    pass

                case TypeSuffix_Node():
                    assert not result.reference and result.array_size is None, "this should never happen"
                        

                    if isinstance(item, ReferenceFlag_Node):
                        result.reference = True
                    elif isinstance(item, ArraySpan_Node):
                        result.array_size = item.size
                

                case str():
                    result.typename = item

        if result.const and result.mut:
            raise ESLSemanticError("`const` and `mut` are mutually exclusive")

        

        return result

    def return_type(self, items):
        return items[0]

    # ========================================================
    # Expression_Nodes
    # ========================================================
    add = binop_functor("+");           subtract = binop_functor("-")
    multiply = binop_functor("*");      divide = binop_functor("/");      modulo = binop_functor("%")
    left_shift = binop_functor("<<");   right_shift = binop_functor(">>")
    less = binop_functor("<");          less_equal = binop_functor("<=")
    greater = binop_functor(">");       greater_equal = binop_functor(">=")
    equal = binop_functor("==");        not_equal = binop_functor("!=")
    bitwise_and = binop_functor("&");   bitwise_xor = binop_functor("^");  bitwise_or = binop_functor("|")
    logical_and = binop_functor("&&");  logical_or = binop_functor("||")

    positive = unop_functor("+");       negate = unop_functor("-")
    logical_not = unop_functor("!");    bitwise_not = unop_functor("~")

    def assign(self, items):
        target, op, value = items
        return AssignExpression_Node(str(op), target, value)

    def member(self, items):
        return MemberAccess_Node(items[0], items[1])

    def array_access(self, items):
        return items[0]                       # just the index expression

    def index(self, items):
        return IndexExpression_Node(items[0], items[1])

    def argument_list(self, items):
        for item in items:
            if not isinstance(item, Expression_Node):
                raise ESLSemanticError(f"invalid argument: {item!r}")
        return ArgumentList_Node(list(items))

    def call(self, items):
        args = items[1] if len(items) > 1 else ArgumentList_Node()
        assert isinstance(items[0], VarRef_Node)
        
        return FuncCall_Node(items[0].name, args)

    # ========================================================
    # Declaration_Nodes
    # ========================================================
    def initializer(self, items):
        return Initializer_Node(items[0])

    @staticmethod
    def split_decl(items):
        typename = next((i for i in items if isinstance(i, Type_Node)), Type_Node())
        id_name = next((i.name for i in items if isinstance(i, Identifier_Node)), None)
        initializer = next((i for i in items if isinstance(i, Initializer_Node)), Initializer_Node(None))
        return typename, id_name, initializer

    def declaration(self, items):
        return Declaration_Node(*self.split_decl(items))

    def struct_member(self, items):
        return StructMember_Node(*self.split_decl(items))

    # ========================================================
    # Decorators
    # ========================================================
    def decorator_type(self, items):
        return DecoratorType_Node(items[0])

    def decorator_value(self, items):
        return DecoratorValue_Node(items[0])

    def decorator_arguments(self, items):
        return items[0] if items else ArgumentList_Node()    # `@foo()` has no children

    def decorator(self, items):
        decorator_type = next(i for i in items if isinstance(i, DecoratorType_Node))
        args = next((i for i in items
                     if isinstance(i, (ArgumentList_Node, DecoratorValue_Node))), None)
        return Decorator_Node(decorator_type.name, args)

    def decorators(self, items):
        return DecoratorList(items)

    # ========================================================
    # Statements
    # ========================================================
    def expression_statement(self, items):
        return ExpressionStatement_Node(items[0])

    def statement(self, items):


        return items[0]

    def block(self, items):


        return StatementBlock_Node(list(items), None, scope=Scope_Node({}, "block"))
        

    def else_clause(self, items):
        return items[0]

    def if_statement(self, items):
        cond, then_block = items[0], items[1]
        else_clause = items[2] if len(items) > 2 and items[2] is not None else StatementBlock_Node([], None)
        #then_block.scope.debug_name = "if_then"
        #else_clause.scope.debug_name = "if_else"

        return IfStatement_Node(cond, then_block, else_clause)

    def while_statement(self, items):
        return WhileStatement_Node(items[0], items[1], Scope_Node({}, "while"))

    def for_init(self, items):  return ForInitializer_Node(items[0])
    def for_cond(self, items):  return ForConditional_Node(items[0])
    def for_step(self, items):  return ForStep_Node(items[0])

    def for_statement(self, items):
        init = next((i for i in items if isinstance(i, ForInitializer_Node)), ForInitializer_Node(None))
        condition = next((i for i in items if isinstance(i, ForConditional_Node)), ForConditional_Node(None))
        step = next((i for i in items if isinstance(i, ForStep_Node)), ForStep_Node(None))
        body = next((i for i in items if isinstance(i, StatementBlock_Node)), StatementBlock_Node([], None))
        body.scope.debug_name = "for_body"
        return ForStatement_Node(init, condition, step, body)
    
    def continue_statement(self, items):
        return ContinueStatement_Node()

    def break_statement(self, items):
        return BreakStatement_Node()

    def return_statement(self, items):
        if items:
            return ReturnStatement_Node(items[0])
        else:
            return None


    # ========================================================
    # Top level
    # ========================================================
    def parameter(self, items):
        pass

    def argument_declaration(self, items):
        type_, name = items
        return Parameter_Node(type_, ident_flatten(name))

    def parameter_list(self, items):
        return ParameterList_Node(items)

    def function_definition(self, items):
        decorators = next((i.decorators for i in items if isinstance(i, DecoratorList)), [])
        params = next((i.parameters for i in items if isinstance(i, ParameterList_Node)), [])
        return_type = next(i for i in items if isinstance(i, Type_Node))
        body = next(i for i in items if isinstance(i, StatementBlock_Node))
        # the function's name is the only Identifier_Node/str left over
        name = next(i for i in items
                    if isinstance(i, (Identifier_Node, str)))

        body.scope.debug_name = f"fn {name}"

        return FunctionDefinition_Node(return_type, ident_flatten(name), list(params),
                                  body, list(decorators))

    def struct_definition(self, items):
        return StructDefinition(
            name=next(i for i in items if isinstance(i, Identifier_Node)),
            members=[i for i in items if isinstance(i, StructMember_Node)],
            virtual=any(isinstance(i, VirtualTag_Node) for i in items),
            decorators=list(next((i for i in items
                                  if isinstance(i, DecoratorList)), [])),
        )

    def entry(self, items):
        return items[0]

    def start(self, items):

        return Program_Node(list(items), globals=Scope_Node({}, debug_name = "globals"))


    # -------------------


    