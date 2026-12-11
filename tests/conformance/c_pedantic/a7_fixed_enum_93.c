enum E : short { A, B = sizeof(A) }; _Static_assert(B == 2, "");
