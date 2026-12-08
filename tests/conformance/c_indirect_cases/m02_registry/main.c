#include "reg.h"
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    reg(f);
    reg(g);
    return fire_all(1) < 0;
}
