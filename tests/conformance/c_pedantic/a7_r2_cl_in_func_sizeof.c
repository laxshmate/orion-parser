int f(void) { return sizeof((int[]){ 1, 2, 3 }); }
enum { G = sizeof((const char[]){ "hello" }) };
