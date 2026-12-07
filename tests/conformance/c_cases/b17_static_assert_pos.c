int f(void);
_Static_assert(1, "a");
struct S { int a; _Static_assert(sizeof(int) == 4, "b"); };
void t(void) {
  _Static_assert(1, "c");
  for (int i = 0; i < 2; i++) { _Static_assert(1, "d"); f(); }
  switch (f()) { case 1: { _Static_assert(1, "e"); } break; default: ; }
  _Static_assert(sizeof(f()) == sizeof(int), "f");
}
union U { _Static_assert(1, "g"); int x; };
