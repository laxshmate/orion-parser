#include "p.h"
int main(void)
{
    return pick(1)(1) + pick(0)(2) < 0; /*@ fa fb */
}
