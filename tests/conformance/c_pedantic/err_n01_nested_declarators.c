int (*(*(*fp)(int))[4])(double);
int (*(*arr[3])(void))(int);
char *(*(**foo[2][8])(void))[];
int one(int a) { return a; }
int (*get(void))(int) { return one; }
int (*(*getget(long))(void))(int) { return get; }
int use(void) { return getget(1)()(2) + get()(3) + (*arr[0])()(4); }
