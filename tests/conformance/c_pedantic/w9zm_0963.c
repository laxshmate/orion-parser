struct s { int m; } sv; float fl; int y; void h(void) { union s { int a; }; sizeof(union s [2]); (union s *)0; _Atomic(union s) x; }
