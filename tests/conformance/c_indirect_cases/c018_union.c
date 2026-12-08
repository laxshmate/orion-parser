// The members of a union are one container.
typedef int (*fn_t)(int);
typedef void (*vfn_t)(void);
union u { fn_t a; vfn_t b; void *p; };
static int f(int x) { return x + 1; }
int main(void)
{
    union u v;
    v.a = f;
    return ((fn_t)v.b)(1) < 0; /*@ f */
}
