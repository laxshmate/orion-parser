#define u8 U8
#define u UU
#define U UUU
#define R RR
#define L LL
#define uR URR
#define u8R U8R
#define LR LRR
u8"x" u"x" U"x" L"x" u'a' U'a' u8'a' L'a'
R"x(raw)x" uR"(r)" u8R"(r)" LR"(r)" R"a(b//c"d)a"
%:define DG 1
DG
#define P(a,b) a##b
P(0x1p,+3) P(1e,+5)
#define S(x) #x
S(0x1p+3) S(1e+5)
