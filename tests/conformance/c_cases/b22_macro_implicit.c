#define CAT(a, b) a##b
#define STR(a) #a
#define TWICE(x) (x() + x())
#define DECL(n) int n(void)
DECL(one);
void t(void) { CAT(o, ne)(); TWICE(two); TWICE(one); }
void u(void) { const char *s = STR(two()); two(); if (s) CAT(tw, o)(); }
int two(void) { return one(); }
