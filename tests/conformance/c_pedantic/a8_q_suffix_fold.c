enum { Q1 = 1.0Q > 0.5Q, Q2 = (int)(2.5q * 2), Q4 = sizeof(1.0q) };
_Static_assert(sizeof(1.0q) == 16, "");
_Static_assert((1.0q + 0x1p-113q) == 1.0q, "");
