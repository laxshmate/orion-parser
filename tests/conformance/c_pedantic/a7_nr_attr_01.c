typedef void nr_fn(void) __attribute__((noreturn)); void plain(void); void (*q)(void) __attribute__((noreturn)) = plain;
