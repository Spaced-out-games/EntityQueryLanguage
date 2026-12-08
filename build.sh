#!/usr/bin/env bash
set -euo pipefail

CC="/c/msys64/ucrt64/bin/gcc.exe"

TEMP_DIR="/tmp"
export TMPDIR="$TEMP_DIR"
export TMP="$(cygpath -w "$TEMP_DIR")"
export TEMP="$TMP"

RUNTIME_SOURCE="ESL_Runtime.c"
RUNTIME_OBJECT="esl_Runtime.o"


compile_runtime() {
    echo "Compiler: $("$CC" -dumpmachine)"
    echo "Compiling native runtime..."

    "$CC" \
        -c "$RUNTIME_SOURCE" \
        -o "$RUNTIME_OBJECT" \
        -O2 \
        -Wall \
        -Wextra

    echo "Runtime compiled: $RUNTIME_OBJECT"
}


link_objects() {
    local input="${1:?Missing input object}"
    local output="${2:?Missing output object}"

    echo "Linking object files..."

    "$CC" \
        -v \
        -r \
        "$input" \
        "$RUNTIME_OBJECT" \
        -o "$output"

    echo "Linked object generated: $output"
}


main() {
    local input="${1:?Usage: ./build.sh <input.o> <output.o>}"
    local output="${2:?Usage: ./build.sh <input.o> <output.o>}"

    compile_runtime
    link_objects "$input" "$output"
}


main "$@"
