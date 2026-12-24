char s[] = { _Generic(0, int: "x") }; int k[sizeof s == 2 ? 1 : -1];
