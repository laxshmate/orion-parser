enum E : int __attribute__((packed)) { A }; _Static_assert(sizeof(enum E) == 4, "");
