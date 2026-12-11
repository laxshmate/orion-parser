enum E : short { A }; _Static_assert(_Generic(A, short: 1, default: 0), "");
