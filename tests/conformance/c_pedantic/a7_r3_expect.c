int x;
enum { X1 = __builtin_expect(5, 1), X2 = __builtin_expect_with_probability(7, 1, 0.5), X3 = __builtin_expect(-1, 0) > 0 };
