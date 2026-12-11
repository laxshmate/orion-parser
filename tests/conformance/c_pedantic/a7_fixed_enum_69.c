struct S { enum E : long { A } bf : 3; }; _Static_assert(sizeof(struct S) == 8, "");
