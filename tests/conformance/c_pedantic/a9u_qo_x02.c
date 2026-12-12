struct P { int a, b; };
enum { A = ((struct P){ 1, 2 }).b };
