char s[] = _Generic(0, int: (char[]){ "abc" }, default: 0); int k[sizeof s == 4 ? 1 : -1];
