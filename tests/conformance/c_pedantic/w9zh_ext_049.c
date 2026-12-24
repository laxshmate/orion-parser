void f(void) { char s[] = (char[]){ "abc" }; int k[sizeof s == 4 ? 1 : -1]; }
