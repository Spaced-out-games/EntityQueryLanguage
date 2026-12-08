#include <stdio.h>

extern int factorial(int n);

int main(void) {
    int result = factorial(5);

    printf("factorial(5) = %d\n", result);

    return 0;
}
