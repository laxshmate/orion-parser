/* asm labels after the declarator of a declaration (audit d01-d05, e21-e23, l01-l03), with `__asm__` and `asm` */
extern int g1(void) __asm__("g1" "_real");
extern int g2(void) __attribute__((nothrow)) __asm__("g2r") __attribute__((pure));
extern int z asm("zz");
int ff(void) asm("ff_real");
typedef int T __asm__("t_label");
int arr[2] __asm__("aa") = {1, 2};
int m1 __asm__("m1r"), m2 __asm__("m2r") = 3;
int labels(void) {
    register int r __asm__("ebx") = 0;
    register int q asm("ecx");
    extern int x __asm__("xr");
    for (int i __asm__("ir") = 0; i < 1; i++)
        r += i;
    asm("" : "=r"(q));
    return r + q + g1() + g2() + z + ff() + arr[0] + m1 + m2 + x;
}
