/* audit8 R23: GNU89 inline (gnu_inline) and C99 inline - which unit provides the external definition, as the
   object files' symbols show (llvm-nm on clang -c) */
#include "decl.h"
/* GNU89 `extern inline`: an inline definition only (no symbol); the external one is b.c's */
__attribute__((gnu_inline)) extern inline int g_ext(int x) { return x + 1; }
/* GNU89 `inline` without extern: the external definition (T) */
__attribute__((gnu_inline)) inline int g_plain(int x) { return x + 2; }
/* the attribute on an earlier declaration is inherited by the definition */
__attribute__((gnu_inline)) extern inline int g_prior(int x);
extern inline int g_prior(int x) { return x + 3; }
/* GNU89 `extern inline`, but another declaration is `inline` without `extern`: external */
inline int g_both(int x);
__attribute__((gnu_inline)) extern inline int g_both(int x) { return x + 4; }
/* the attribute on a declaration that is not `inline` is ignored (Clang warns): C99 rules, `extern`: external */
__attribute__((gnu_inline)) int g_ignored(int x);
extern inline int g_ignored(int x) { return x + 5; }
/* C99: every declaration `inline` without `extern` -> inline definition; the external one is b.c's */
inline int c_inl(int x) { return x * 2; }
/* C99: `extern inline` -> external definition */
extern inline int c_ext(int x) { return x * 3; }
/* C99: a later plain declaration makes the definition external */
inline int c_later(int x) { return x * 4; }
int c_later(int x);
/* two declarators: the attribute after the second one is that one's */
extern inline int d_one(int x), d_two(int x) __attribute__((gnu_inline));
extern inline int d_one(int x) { return x - 1; }
extern inline int d_two(int x) { return x - 2; }
static inline int s_inl(int x) { return x; }
int use_a(void) {
    return g_ext(1) + g_plain(1) + g_prior(1) + g_both(1) + g_ignored(1) + c_inl(1) + c_ext(1) + c_later(1)
           + d_one(1) + d_two(1) + s_inl(1);
}
