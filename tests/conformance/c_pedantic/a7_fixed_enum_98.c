enum E : unsigned long { A }; _Static_assert(sizeof(enum E) == 8 && _Alignof(enum E) == 8, "");
