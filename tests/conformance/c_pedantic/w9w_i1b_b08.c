int g;
enum { A = ((struct { int a; int b; }){ 1, g }).a };
