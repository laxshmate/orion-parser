#define CALL(x) x()
void a(void) { { extern int q(int); q(1); } q(2); }
void b(void) { r(); { int r = 0; r++; } r(); }
void c(void) { CALL(s); s(); }
void d(void) { s(); nowhere(); if (r()) nowhere(); }
int q(int v) { return v; }
int r(void) { return 1; }
int s(void) { return q(r()); }
void e(void) { q(s()); nowhere(); }
