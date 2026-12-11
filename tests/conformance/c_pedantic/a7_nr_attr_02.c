typedef void nr_fn(void) __attribute__((noreturn)); void plain(void); nr_fn *r = plain;
