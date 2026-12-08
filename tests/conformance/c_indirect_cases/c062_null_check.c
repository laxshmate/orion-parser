// A pointer tested before the call.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static fn_t optional;
int main(void)
{
    int r = 0;
    if (optional)
        r = optional(1); /*@ f */
    optional = f;
    if (optional)
        r += optional(2); /*@ f */
    return r < 0;
}
