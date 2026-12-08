#include "ops.h"
int main(void)
{
    int i, r = 0;
    for (i = 0; i < 3; i++)
        r += table[i](i); /*@ a b c */
    return r + total(0) < 0;
}
