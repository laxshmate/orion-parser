#include "get.h"
int main(void)
{
    fn_t p = 0;
    get(&p);
    return p(1) < 0; /*@ f */
}
