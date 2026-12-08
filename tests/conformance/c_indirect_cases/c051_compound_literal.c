// Compound literals: a struct and an array with function pointers.
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
int main(void)
{
    int r = ((struct ops){ a }).cb(1); /*@ a */
    r += ((fn_t[]){ b, c })[1](1); /*@ b c */
    return r < 0;
}
