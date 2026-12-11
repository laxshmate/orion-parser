enum E : unsigned char { A } x; _Static_assert(_Alignof(enum E) == 1, "");
