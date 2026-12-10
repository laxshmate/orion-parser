#define F(a,...) #__VA_OPT__(a)
const char *s = F(1, 2);
const char *t = F(1);
