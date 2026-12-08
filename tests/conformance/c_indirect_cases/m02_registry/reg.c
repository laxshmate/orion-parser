#include "reg.h"
static fn_t handlers[4];
static int count;
void reg(fn_t h) { handlers[count++] = h; }
int fire_all(int v)
{
    int i, r = 0;
    for (i = 0; i < count; i++)
        r += handlers[i](v); /*@ f g */
    return r;
}
