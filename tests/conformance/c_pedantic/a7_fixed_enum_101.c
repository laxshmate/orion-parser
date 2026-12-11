enum E : unsigned char { A }; struct S { enum E b : 8; }; _Static_assert(sizeof(struct S) == 1, "");
