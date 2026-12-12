int g;
enum { A = ((union { int a; }){ g }).a };
