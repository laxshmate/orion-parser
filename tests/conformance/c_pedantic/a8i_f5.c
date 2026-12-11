#define A(x) #x
#define B(x) A(x)
const char *s = B("é");
