int f(void);
enum { LO = 1, HI = 5 };
int c1(int x) { switch (x) { case 1 ... 3: return 1; case 4: return 2; case LO+10 ... HI+10: return 3; case sizeof(int) * 10 ... sizeof(long) * 10 + 1: return 4; default: return 0; } }
int c2(int x, int y) { switch (x) { case 'a' ... 'z': switch (y) { case 0 ... 9: return f(); case 10: break; default: ; } break; } return 0; }
int c3(int x) { switch (x) case 1 ... 2: return 1; return 0; }
int c4(int x) { switch (x) { case 1 ...3: ; case 100 ... 100: ; case -5 ... -2: f(); } return 0; }
