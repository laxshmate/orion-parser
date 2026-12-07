int la(void) { return 0; }
#line 50
int lb(void) { return la(); }
#line 10 "other.c"
int lc(void) { return lb(); }
