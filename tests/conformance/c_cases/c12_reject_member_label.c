/* rejected (clang too): asm label on a member */
struct s { int a __asm__("x"); };
