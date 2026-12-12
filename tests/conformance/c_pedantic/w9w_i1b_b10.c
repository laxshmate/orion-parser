int f(void);
enum { A = ((struct { int a; }){ f() }).a };
