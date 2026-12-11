/* audit8 A5 (regression of the GNU view): __LINE__ in a macro's arguments over several lines - GNU cpp 11 gives
   the line where the invocation begins, clang the line of the closing parenthesis.  The GNU view takes the .c
   (the tokens differ only where __LINE__ / __TIME__ / __DATE__ was expanded), not "no GNU view". */
#define AT __LINE__
#define SUM(a, b) ((a) + (b) + AT)
int f(int x) {
    return SUM(x,
               2) + __COUNTER__ + __COUNTER__;
}
int g(void) { return f(SUM(1,
                           AT)); }
