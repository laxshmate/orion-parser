int f(int *p) { return *(__typeof__(*p) __attribute__((may_alias)) *)p; }
