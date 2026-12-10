/* GNU local labels (__label__, LabelDecl) and __real__ / __imag__ (UnaryOperator __real / __imag) */
#define TRY(v) ({ __label__ out; int r_ = (v); if (r_ < 0) goto out; r_ = r_ * 2; out: r_; })
int g(int);
int locals(int x) {
    int a = TRY(x), b = TRY(g(x));
    {
        __label__ again, done;
        int n = 0;
    again:
        if (n++ < 3) goto again;
        __asm__ goto("" : : "r"(n) : : done);
        n = 0;
    done:
        a += n;
    }
    void *p = ({ __label__ l; l: && l; });
    return a + b + (p != 0);
}
double parts(_Complex double z) {
    double r = __real__ z, i = __imag z;
    __real__ z = 1.0;
    __imag__ z += r;
    __asm__("" : "=r"(__real__ z) : "r"(i));
    return __real z + __imag__ z;
}
