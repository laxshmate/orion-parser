#define AND(a, b) a && b
enum { K = 5 }; _Static_assert(AND(K > 1, K < 3), "m");
