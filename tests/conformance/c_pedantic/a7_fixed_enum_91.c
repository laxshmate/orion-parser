enum E : int { A }; _Static_assert(_Generic(A, int: 1, default: 0), "");
