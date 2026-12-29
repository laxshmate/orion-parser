#include <stdio.h>
struct st { int m; } st, *sp; enum e { NULL_ } ; int i, *p, ar[3], **pp; const char *q; char *cp; unsigned char *up; void *v; const void *cv; long l; double d; void fn(void); void **vp; volatile int *volp; _Bool b; _Atomic int *ap; struct h *hp; static const char sf[] = "%p"; const char *const ccf = "%p"; char cfa[] = "%p"; static const char *const sfa = "%d%p"; const char *ncf = "%p"; extern const char gf[]; char *fa(const char *); const char *fmtarg(const char *) __attribute__((format_arg(1))); char bu[99];
#define FM "%p"
#define PR(...) CALL(__VA_ARGS__)

#pragma clang diagnostic push

#pragma clang diagnostic ignored "-Wformat"
void h(void) { printf(__builtin_choose_expr(1, " %[a-z]x%-p %f", 0), q, p); }
#pragma clang diagnostic pop
void h2(void) { printf("%p", (void *)p);  }
