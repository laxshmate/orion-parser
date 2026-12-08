// A function that returns the address of a slot.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static fn_t current;
static fn_t *slot(void) { return &current; }
int main(void)
{
    *slot() = f;
    return (*slot())(1) < 0; /*@ f */
}
