struct P { int x, y; };
enum { G = sizeof(__typeof__((struct P){ 1, 2 })) };
