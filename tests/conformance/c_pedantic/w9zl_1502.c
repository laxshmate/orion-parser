enum { E1 = 8 }; int y; struct z { __attribute__((aligned(E1), unused)) const int __attribute__((aligned(y))) : u __attribute__((aligned, section(1))) __asm__; } v;
