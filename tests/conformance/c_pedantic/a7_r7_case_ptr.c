int g;
int f(int x) { switch (x) { case &g: return 1; } return 0; }
