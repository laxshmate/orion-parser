int	a	=	1;	/* 日本語 */	int b = a;
int f(void) { const char *s = "αβγ"; int 名前 = 1;	return 名前 + b + s[0]; }
int h(void) { return /* ✓✓ */ f() + /* 😀 */ b; }
