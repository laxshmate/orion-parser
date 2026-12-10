enum A { A0 = -2, A1, A2, A3 = 0x7ffffffe, A4 };
enum B { B0 = 0xffffffffu, B1 = 1 };
enum C { C0 = 0x100000000LL, C1 };
enum D { D0 = (enum A)5 + A4 };
int a = A4, b = B0 > 0, c = sizeof(enum C), d = sizeof(enum B), e = sizeof(C0);
int f = _Generic(B0, unsigned: 1, int: 2, default: 3);
int g = _Generic(C1, long: 1, long long: 2, default: 3);
int h = _Generic((enum B)0, unsigned: 1, int: 2, default: 3);
int i = _Generic(A0, int: 1, default: 2);
