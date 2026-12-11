enum E : unsigned char { A = 1, B = 255 }; _Static_assert(sizeof(enum E) == 1, ""); _Static_assert(sizeof(A) == 1, "");
