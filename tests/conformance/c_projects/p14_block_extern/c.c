/* the same names with internal linkage: a block-scope extern after them refers to them (C17 6.2.2p4) */
static int q(int x) { return x + 1; }
static int g = 7;
int c_use(void) { extern int q(int); extern int g; return q(g); }
