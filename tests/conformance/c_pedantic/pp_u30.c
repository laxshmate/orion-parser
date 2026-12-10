#define F(a, ...) a + __VA_ARGS__ 0
int x = F(1);
#define G(a, ...) a , ## __VA_ARGS__
int y[] = { G(1, 2) };
