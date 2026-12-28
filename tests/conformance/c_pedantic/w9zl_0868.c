enum e { A }; enum __attribute__((aligned(16))) e x; _Static_assert(__alignof__(x) == 4, "");
