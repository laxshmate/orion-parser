/* audit8 R2-R5, R9: literal types and lengths, q suffix, _Bool enumerations, __real__ / __imag__ (x86-64) */
#define T(x) _Generic((x), int: 1, unsigned: 2, long: 3, unsigned long: 4, long long: 5, unsigned long long: 6, default: 9)
#define S(x) _Generic((x), char *: 1, int *: 3, unsigned short *: 4, unsigned int *: 5, default: 9)
#define R(x) _Generic((x), char: 1, short: 2, int: 3, float: 4, long long: 5, default: 9)
char c; short s; _Complex int ci; float f; _Complex float cf;
enum B : _Bool { BF, BT };
enum {
  L12 = T(1ull), L13 = T(1LL), L18 = T(1Ull), L2 = T(2147483648), L9 = T(0x8000000000000000), L23 = T(1ll + 1ll),
  S7 = sizeof("a" U"bc"), S11 = sizeof(u"\U0001F600"), S28 = sizeof("\U0001F600"), S9 = sizeof(u8"\u00e9"),
  S13 = sizeof(u"\xffff\U00010000"), S15 = S(L"x"), S16 = S("a" u"b"),
  Q1 = 1.0Q > 0.5Q, Q2 = (int)(2.5q * 2), Q3 = (1.0q + 0x1p-112q) > 1.0q, Q4 = sizeof(1.0q),
  Q6 = (1.0Q + 0x1p-113Q) > 1.0Q, Q8 = (long long)((__float128)1 / 7 * 0x1p62Q) & 0xffffff,
  V19 = (enum B)5, V20 = (enum B)0.5, V21 = (enum B)0,
  RA = R(__real__ c), RB = R(__imag__ s), RC = R(__imag__ ci), RD = R(__imag__ f), RE = R(__real__ cf),
  RF = R(__real__ 5lli), RG = R(__imag__ (7 + 5i)),
  H1 = 0x1p1100L > 0x1p1000L, H2 = (int)(0x1p1030L / 0x1p1025L), H3 = __builtin_isinf(0x1p1024),
};
int use(void) { return L12 + S7 + Q1 + V19 + RA + H1; }
