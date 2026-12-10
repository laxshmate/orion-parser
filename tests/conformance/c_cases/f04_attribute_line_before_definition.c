/* audit6 R31: a definition whose attributes stand on the line before begins there (Clang's FunctionDecl begin) */
int printf(const char *, ...);
__attribute__((format(printf, 1, 2)))
int say(const char *fmt, ...) { (void)fmt; return 0; }
__attribute__((noinline))
static int helper(int x) { return x + 1; }
int main(void) { return say("%d", 1) + helper(2); }
