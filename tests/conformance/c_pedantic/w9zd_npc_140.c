enum e { E0, E1 }; struct s; typedef void V; typedef int F(void); extern int (*f)(void); extern int (*g)(int); 
#pragma GCC diagnostic ignored "-Wstrict-prototypes"
extern int (*k)(); extern F fn; extern int *p; extern const int *cp; extern char *c; extern void *v; extern const void *cv; extern struct s *s; extern V *tv; extern int **pp; extern int n; void t(void) { (void)(f == __builtin_choose_expr(1,(void *)0,1)); }
