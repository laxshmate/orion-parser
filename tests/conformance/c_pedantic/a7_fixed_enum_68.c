struct S { enum E : unsigned char { A } a; char b; }; _Static_assert(sizeof(struct S) == 2, "");
