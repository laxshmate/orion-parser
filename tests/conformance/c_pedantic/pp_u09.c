#define F(a, ...) a , ## __VA_ARGS__
int x[] = { F(1) };
