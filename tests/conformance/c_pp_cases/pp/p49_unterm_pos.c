#define f(a) f(x * (a))
#define g f
#define h g(~
#define str(x) # x
#define xstr(s) str(s)
xstr(h)
