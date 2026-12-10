// CLANG-FLAGS: -fgnu-keywords
/* the GNU keyword `asm` (Clang -std=c17 needs -fgnu-keywords for it; Orion's graph analysis takes it in GNU mode) */
asm(".globl orion_marker2\n\t.set orion_marker2, 0");
extern int other(void) __asm__("other_real");

int kw(int c, int v) {
    asm volatile("addl %1, %0" : "+r"(c) : "r"(v));
    asm("nop");
    asm inline volatile("nop");
    if (c)
        asm goto("" : : : : out);
    return c;
out:
    asm __volatile__("" ::: "memory");
    return 0;
}

int not_keyword(int asm_like) {
    int r = asm_like;
    asm("" : "=r"(r) : "0"(r));
    return r;
}
