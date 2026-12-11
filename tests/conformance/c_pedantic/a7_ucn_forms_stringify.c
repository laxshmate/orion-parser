#define CAT(a, b) a##b
#define S(x) #x
#define XS(x) S(x)
const char *s = XS(CAT(caf, \u00e9));
