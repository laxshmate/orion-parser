#ifdef CONFIG_A
int mode = 1;
#elifdef CONFIG_B
int mode = 2;
#else
int mode = 3;
#endif
