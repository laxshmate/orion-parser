void plain(void); void (*q)(void) __attribute__((noreturn)); void g(void) { q = plain; }
