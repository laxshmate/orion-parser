// MACROS: P Q
#include "v23_redecl.h"
#ifndef Q
int lvl = 1;
void hook(int v) { lvl = v; }
typedef int T2;
struct S2 { int a; };
#endif
#ifdef Q
int lvl = 2;
void hook(int v) { lvl = v + 1; }
typedef int T2;
struct S2 { int b; };
#endif
int always(void) { T2 t = lvl; hook(t); return t; }
