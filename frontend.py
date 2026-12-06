"""Future milestones: parser frontend and parse-tree transformation."""

# TODO M5-M6: Implement parser/frontend integration.


"""
frontend.py
COMP 265 — TinyLang Project

Purpose
-------
This module implements the frontend connection between:

	TinyLang source code
			|
			v
	   grammar.lark
			|
			v
		Lark Parser
			|
			v
	   Parse Tree
			|
			v
	  AST Transformer
			|
			v
		   AST

IMPORTANT FOR STUDENTS
----------------------
This file is a STARTING FRAMEWORK.

You must customize the Transformer methods so that they agree with:

1. YOUR grammar.lark
2. YOUR TinyLang syntax
3. YOUR AST node definitions in ast_nodes.py
4. YOUR M0/M1/M2 language-design decisions

Do NOT simply copy the instructor's example grammar or AST design.
"""

from pathlib import Path
from typing import Iterator

from lark import Lark, Transformer, ParseTree, Tree, Token
from lark.exceptions import UnexpectedInput, VisitError

# ------------------------------------------------------------
# AST IMPORTS
# ------------------------------------------------------------
#
# Customize this import list so that it matches the AST classes
# you define in ast_nodes.py.
#
# Example AST node names are provided below.

from ast_nodes import *
from config import POSITIVES, NEGATIVES, SPLITTER


# ============================================================
# 1. LOCATE grammar.lark
# ============================================================

from config import GRAMMAR_PATH


# ============================================================
# 2. CREATE THE LARK PARSER
# ============================================================

def create_parser(grammar_path: str) -> Lark:
	"""
	Create and return the Lark parser used by TinyLang.

	The parser reads grammar.lark and uses the grammar to
	determine whether TinyLang source code is syntactically
	valid.

	Students:
		If your start rule has a different name, change
		start="start" below.
	"""

	return Lark.open(
		grammar_path,
		#parser="lalr",
		parser="earley",
		start="start"
	)





from ESLTranslator import ESLTransformer

# ============================================================
# 4. CREATE TRANSFORMER
# ============================================================



# ============================================================
# 5. PARSE SOURCE INTO A PARSE TREE
# ============================================================

def parse_tree(parser: Lark, source: str) -> ParseTree:
	"""
	Parse TinyLang source and return the Lark parse tree.

	This function is useful when studying or debugging the
	grammar.

	Example:

		tree = parse_tree("show 5;")

		print(tree.pretty())
	"""

	return parser.parse(source)


# ============================================================
# 6. CONVERT SOURCE DIRECTLY TO AST
# ============================================================

def parse(source: str) -> Tree:
	"""
	Parse TinyLang source and transform the resulting
	structure into an AST.

	Pipeline:

		source
		  |
		  v
		parser
		  |
		  v
	  parse tree
		  |
		  v
	  transformer
		  |
		  v
		 AST
	"""

	tree = parse_tree(source)

	ast = transformer.transform(tree)

	return ast


# ============================================================
# 7. SYNTAX VALIDATION
# ============================================================

def is_valid(source: str) -> bool:
	"""
	Return True if the source is syntactically valid
	according to grammar.lark.

	Return False otherwise.

	This is particularly useful for positive and negative
	grammar tests.
	"""

	try:

		parser.parse(source)

		return True

	except UnexpectedInput:

		return False


# ============================================================
# 8. FRIENDLY PARSE ERROR REPORTING
# ============================================================

def check_syntax(source: str) -> str:
	"""
	Attempt to parse the source and print a useful syntax
	result.

	Returns True for syntactically valid input.
	Returns False for syntactically invalid input.
	"""

	try:

		parser.parse(source)

		print("Syntax OK")

		return True

	except UnexpectedInput as error:

		print("Syntax Error")
		print(error)

		return False

from utilities import pretty_ast

# ============================================================
# 9. DEMONSTRATION / DEVELOPMENT DRIVER
# ============================================================




@dataclass
class BlockInfo:
	text: str
	pass_expected: bool

	def passed(self, actual: bool) -> bool:
		return actual == self.pass_expected


@dataclass
class BlockIterator:
	blocks: list[BlockInfo]
	index: int = 0

	def __iter__(self) -> "BlockIterator":
		return self

	def __next__(self) -> tuple[str, bool]:
		if self.index >= len(self.blocks):
			raise StopIteration
		result = self.blocks[self.index]
		self.index += 1
		return result


def get_blocks(positives: list[str], negatives: list[str], splitter: str) -> list[BlockInfo]:
	positive_blocks: list[BlockInfo] = []
	negative_blocks: list[BlockInfo] = []



	for path in positives:
		with open(path, "r") as source_file:
			source = source_file.read()
			blocks = source.split(splitter)
			positive_blocks = [BlockInfo(block, True) for block in blocks]

	for path in negatives:
		with open(path, "r") as source_file:
			source = source_file.read()
			blocks = source.split(splitter)
			negative_blocks = [BlockInfo(block, False) for block in blocks]

	return negative_blocks + positive_blocks


def print_src(src: str):
	print("\n\n\n\n\n\n\n\n\n")
	print("======================== CODE BLOCK ========================")
	print(src)

def print_tokens(tokens: Iterator[Token]):
	print("======================== TOKENS ========================")
	for token in tokens:
		print(f"{token.type:<18} {token.value!r} line={token.line} col={token.column}")

def print_parse_tree(parse_tree: ParseTree):
	print("======================== PARSE TREE ========================")
	print(parse_tree.pretty())

def print_ast(AST: Tree, print_header: bool = True):
	if print_header:
		print("======================== AST ========================")
	print(pretty_ast(AST, True, True))

def print_status(should_pass: bool, did_pass: bool, error: str):
	print("======================== ERRORS ========================")

	if isinstance(error, str) and error != "":
		print(error)

	print("======================== STATUS ========================")
	print("PASSED!!!" if should_pass == did_pass else "FAILED!!!")
	print(f"expected: {should_pass}; actual: {did_pass}")

def print_block(src: str, tokens: Iterator[Token], tree: ParseTree, AST: Tree, should_pass: bool, did_pass: bool, error: str | None) -> None:
	if src is not None:
		print_src(src)
	if tokens is not None:
		print_tokens(tokens)
	if tree is not None:
		print_parse_tree(tree)
	if AST is not None:
		print_ast(AST)
	
	print_status(should_pass, did_pass, error)
		
	print("\n\n\n\n\n\n\n\n\n")


def demo_driver(parser: Lark, AST_transformer: Transformer, positives: list[str], negatives: list[str], splitter: str):


	# merge them
	all_blocks = get_blocks(positives, negatives, splitter)
	
	for block_info in all_blocks:
		src = block_info.text
		tokens = parser.lex(src)
		tree = parse_tree(parser, src)

		print_block(src, tokens, tree, AST_transformer, block_info.pass_expected)
		

if __name__ == "__main__":
	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()
	demo_driver(parser, transformer, POSITIVES, NEGATIVES, SPLITTER)
