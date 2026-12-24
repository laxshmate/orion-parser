/* a block-scope function declaration before the definition in the same file: the definition's calls are its own */
static int h(void) { return 1; }
void a(void) { extern int q(void); }
void a2(void) { int q(void); q(); }
int q(void) { return h(); }
