#define F(...) __VA_OPT__(1) 2
int x = F();
