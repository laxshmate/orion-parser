#include "h.h"
static int f(int x) { return x + 1; }
int main(void)
{
    hook = f;
    return fire(1) < 0;
}
