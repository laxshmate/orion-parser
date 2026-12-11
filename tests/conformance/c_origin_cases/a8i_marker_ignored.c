/* audit8 A5: a line marker GNU cpp 11 ignores (flag 2 with nothing to leave) - clang rejects it, so the
   all-nodes comparison reads GCC's resolved copy (c_gnu_pp_oracle.gnu_view) */
#define TWICE(x) ((x) + (x))
#line 10 "a8i_marker_ignored.c"
# 300 "m.c" 2
int f(int x) { return TWICE(x) + __LINE__; }
#if 0
int g(void) { return 1; }
#endif
int h(void) { return f(TWICE(2)); }
