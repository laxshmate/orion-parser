static int inc(int x) { return x + 1; }
static int dec(int x) { return x - 1; }

int (*getf(int x))(int) { return x ? inc : dec; }

void (*signal2(int sig, void (*func)(int)))(int) { (void)sig; return func; }

typedef int (*op_t)(int);
op_t pick(int k) { return k > 0 ? inc : dec; }

int use(void)
{
    int r = 0;
    r += getf(1)(2);          /* outer call is indirect, getf direct */
    r += (*getf(0))(3);
    r += (inc)(4);            /* parenthesized name: direct in clang */
    r += (*inc)(5);           /* explicit deref of function: not a DeclRef callee */
    r += (**inc)(6);
    r += (&inc)(7);
    r += ((inc))(8);
    r += pick(1)(9);
    signal2(1, 0);
    return r;
}
