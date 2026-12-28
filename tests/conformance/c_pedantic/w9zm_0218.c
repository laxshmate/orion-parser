typedef char A[]; A x = "abc"; int kk[sizeof x == 4 ? 1 : -1]; A y = "ab", z = { "abcd" }; int kz[sizeof y == 3 && sizeof z == 5 ? 1 : -1];
