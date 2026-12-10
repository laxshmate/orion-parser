/* GNU asm statements (GCCAsmStmt) and file-scope asm (FileScopeAsmDecl); asm labels stay dropped */
struct pair { int lo, hi; };
extern int helper(int) __asm__("helper_real");
__asm__(".globl orion_marker\n\t.set orion_marker, 0");
#define BARRIER() __asm__ __volatile__("" : : : "memory")

static int twice(int v) { return v + v; }

int plain(int c, int val) {
    __asm__("addl %1, %0" : "=r"(c) : "r"(val));
    return c;
}

int qualified(int c, unsigned char v, int *p) {
    __asm__ volatile("addl %1, %0" : "+r"(c) : "r"((int)v));
    __asm__ __volatile__("nop");
    __asm volatile("nop");
    __asm__ inline("nop");
    __asm__ __inline__ volatile("" : : "m"(*p));
    __asm__ __volatile("" : "+m"(p[1]));
    return c;
}

int named(struct pair *s, int a, int b) {
    int lo, hi;
    __asm__("movl %[x], %[lo]\n\tmovl %[y], %[hi]"
            : [lo] "=r"(lo), [hi] "=&r"(hi)
            : [x] "r"(a + 1), [y] "g"(twice(b)));
    __asm__("" : "+r"(s->lo), "=m"(s->hi) : "r"((a)), "i"(4) : "cc");
    return lo + hi;
}

void clobbers(void) {
    __asm__("" ::: "memory");
    __asm__ volatile("" : : : "cc", "memory");
    BARRIER();
}

int branches(int x) {
    if (x > 2)
        __asm__ goto("cmpl $0, %0\n\tje %l1" : : "r"(x) : "cc" : zero);
    for (int i = 0; i < x; i++)
        __asm__ volatile goto("jmp %l[done]" : : : : done, zero);
    return x;
zero:
    return 0;
done:
    __asm__("");
    return -1;
}

int outputs(int a, int b) {
    int q, r;
    __asm__("cltd\n\tidivl %4" : "=a"(q), "=d"(r) : "a"(a), "0"(a), "r"(b) : "cc");
    register int rb __asm__("ebx") = q;
    __asm__("" : "+r"(rb));
    return q + r + rb;
}
