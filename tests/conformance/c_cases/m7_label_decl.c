int f(void);
void t(int c) { lab: int x = f(); switch (c) { case 1: int y = f(); default: ; } if (x) goto lab; }
