int n; int f(void);
enum { A = 0 ? 1 / 0 : 2, B = 0 && 1 % 0, C = sizeof(1 / 0) };
enum { D = 0 ? n : 2, E = 0 && f(), F = 1 || (n = 1) };
