int x = 1 +; 
#define G 1
#define F(a,...) #__VA_OPT__(a)
int y = F(1, 2);
