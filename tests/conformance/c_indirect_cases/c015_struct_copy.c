// A struct copied by value and by memcpy: the members are per type, so nothing is lost.
#include <string.h>
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int f(int x) { return x + 1; }
int main(void)
{
    struct ops a = { f };
    struct ops b = a;
    struct ops c;
    memcpy(&c, &a, sizeof a);
    return b.cb(1) + c.cb(2) < 0; /*@ f */
}
