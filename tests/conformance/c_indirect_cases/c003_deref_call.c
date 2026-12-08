// (*p)(x) and (*f)(x) call through a function designator.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    fn_t p = g;
    int a = (*p)(1); /*@ g */
    int b = (*f)(2); /*@ f */
    return a + b < 0;
}
