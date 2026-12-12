int g;
enum { A = ((struct { int a; }){ g + 1 }).a };
