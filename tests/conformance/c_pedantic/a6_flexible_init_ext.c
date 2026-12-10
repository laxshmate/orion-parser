struct msg { int n; char body[]; };
static struct msg hello = { 5, "hello" };
int len(void) { return hello.n; }
