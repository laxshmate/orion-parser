int f(a, b) __attribute__((aligned(({ 8; })))) int *x __attribute__((cleanup(u))) __asm__("r"); { }
