
import argparse
import subprocess
import sys
from pathlib import Path

from llvmlite import ir

from ESL_Parser import create_parser, GRAMMAR_PATH
from ESL_AST_Transformer import ESLTransformer
from ESL_Semantic_Analysis import validate
from ESL_Interpreter import ESLInterpreter
from ESL_Compiler import ESLCompiler

from ESL_IR_Types import (
	FunctionTable,
	NativeFunction,
	ResolvedTypeTable,
	primitive_types,
	i32_t,
	void_t)

from ESL_Runtime import print_i32_wrapper

def register_native_functions(compiler: ESLCompiler) -> None:
	print_i32 = ir.Function(
		compiler.module,
		ir.FunctionType(
			ir.VoidType(),
			[ir.IntType(32)],
		),
		name="print_i32",
	)

	compiler.global_functions["print_i32(i32)"] = print_i32



def create_function_table() -> FunctionTable:
	"""Create the default ESL function registry."""

	functions = FunctionTable()

	functions.register_native_function(
		NativeFunction(
			name="print_i32",
			parameter_types=[i32_t],
			return_type=void_t,
			implementation=print_i32_wrapper)
	)

	return functions


def load_and_validate(source_path: Path):
	"""Parse and semantically validate an ESL source file."""

	if not source_path.is_file():
		raise FileNotFoundError(f"Source file not found: {source_path}")

	source = source_path.read_text(encoding="utf-8")

	parser = create_parser(GRAMMAR_PATH)
	transformer = ESLTransformer()

	type_table = ResolvedTypeTable(
		unresolved_types=[],
		primitive_types=primitive_types)

	functions = create_function_table()

	status = validate(
		source,
		parser,
		transformer,
		functions,
		type_table)

	return status.AST, type_table, functions


def run_interpreter(
	ast,
	type_table,
	functions) -> None:
	"""Execute a validated ESL program."""

	interpreter = ESLInterpreter(
		ast,
		type_table,
		functions)

	interpreter.execute()
def run_compiler(
    ast,
    type_table,
    functions,
    output_path: Path,
) -> None:
    """Compile ESL and link it with the native runtime."""

    output_path = output_path or Path("PROGRAM.o")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    intermediate_path = output_path.with_name(
        f"{output_path.stem}.esl.o"
    )

    compiler = ESLCompiler()
    register_native_functions(compiler)

    # Generate the ESL object file.
    compiler.compile_program(
        ast,
        type_table,
        functions,
        path=str(intermediate_path),
    )

    script_path = Path(__file__).parent / "build.sh"
    bash_path = Path("C:/msys64/usr/bin/bash.exe")

    # Compile the runtime and link both objects.
    subprocess.run(
		[
			str(bash_path),
			str(script_path),
			str(intermediate_path.resolve()),
			str(output_path.resolve()),
		],
		check=True,
	)

    print(f"Linked object generated: {output_path}")


def main() -> None:
	parser = argparse.ArgumentParser(description="Entity Shader Language")

	parser.add_argument(
		"source",
		type=Path,
		help="Path to the ESL source file")

	parser.add_argument(
		"--backend",
		choices=["interpreter", "compiler"],
		default="interpreter",
		help="Execution backend (default: interpreter)")

	parser.add_argument(
		"-o",
		"--output",
		type=Path,
		default=Path("a.o"),
		help="Output object file (compiler backend)")

	args = parser.parse_args()

#try:
	ast, type_table, functions = load_and_validate(args.source)

	if args.backend == "interpreter":
		run_interpreter(
			ast,
			type_table,
			functions)

	elif args.backend == "compiler":
		run_compiler(
			ast,
			type_table,
			functions,
			args.output)

#except Exception as error:
#print(
#	f"ESL error: {error}",
#	file=sys.stderr,
#)
#sys.exit(1)


if __name__ == "__main__":
	main()
