#include "apply.h"
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    return apply(f, 1) + apply(g, 2) < 0;
}
