///
/// 		ESL_Runtime.c
///
///			PURPOSE: This is the native C code that is compiled to an object file. main.py takes this and produces a final executable that you can run
///

#include <stdio.h>

extern void esl_main();

int main(void) {
	// calls the ESL entry point
	esl_main();

    return 0;
}

void print_i32(int x) {
    printf("%d", x);
}
