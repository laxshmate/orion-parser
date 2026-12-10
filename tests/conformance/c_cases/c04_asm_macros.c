/* asm statements and operands from macros (audit k06, k11, m01-m03): the .i comparison compares a column only
   where the .i line is the source line up to it; check_c_macro_origin --all-nodes compares the .c places */
#define IN(v) "r"(v)
#define ASM_ADD(o, i) __asm__("addl %1, %0" : "+r"(o) : IN(i))
#define OUT(x) "=r"(x)
#define VOL volatile
#define NOP() __asm__ __volatile__("nop")
int macros(int a, int b) {
    int r;
    ASM_ADD(a, b);
    ASM_ADD(a,
            b + 1);
    __asm__ VOL ("" : OUT(r) : IN(a));
    NOP(); __asm__("" : OUT(r) : "r"(b));
    return a + r;
}
