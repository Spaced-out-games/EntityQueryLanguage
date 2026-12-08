#from ASTTranslator import ESLTransformer

from config import AUTHOR, DESCRIPTION, LANGUAGE_NAME, VERSION
from ESL_AST_Transformer import ESLTransformer
from frontend import demo_driver


def show_project_identity() -> None:
	print(f"Welcome to {LANGUAGE_NAME} Version {VERSION}")
	print(DESCRIPTION)
	print(f"Designed by: {AUTHOR}")

global source
global parser

if __name__ == "__main__":
	show_project_identity()
	demo_driver(ESLTransformer)
