enum { K = 5 }; _Static_assert(K > 1 && _Generic(K, int: 0, default: 1), "g");
