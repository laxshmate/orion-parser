struct big { long double ld; char c; };
static struct big g;
int a1 = _Alignof(g);
int a2 = __alignof__(g.c);
int a3 = __alignof__(struct big);
