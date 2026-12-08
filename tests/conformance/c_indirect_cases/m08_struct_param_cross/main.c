#include "ops.h"
static int f(int x) { return x + 1; }
int main(void)
{
    struct ops s;
    s.cb = f;
    return call(&s, 1) < 0;
}
