int f(int); int g(int); typedef int (*fp)(int);
int c1(int x) { return (f)(x) + (*f)(x) + (&f)(x) + (**f)(x); }
int c2(int x) { return (0 ? f : g)(x) + (f, g)(x); }
fp getf(int);
int c3(int x) { return getf(x)(x); }
fp tab[2] = { f, g };
struct T { fp m; } st = { f };
int c4(int x) { return tab[0](x) + st.m(x) + ((int(*)(int))f)(x) + ((fp)g)(x); }
int c5(int x) { return (((f)))(x) + ((void(*)(void))f, 0); }
int c6(int x) { return ((f))((g)(x)); }
