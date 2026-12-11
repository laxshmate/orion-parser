struct P { int x, y; };
enum { L1 = ((struct P){ 1, 2 }).y };
