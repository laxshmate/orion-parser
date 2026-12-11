void plain(void); void (**pp)(void) __attribute__((noreturn)); void (**qq)(void); void g(void) { pp = qq; }
