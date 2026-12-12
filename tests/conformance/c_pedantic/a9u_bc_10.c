int g; char ga[4];
enum { E = __builtin_bit_cast(int, ga) };
int (*p)[E] = 1;
