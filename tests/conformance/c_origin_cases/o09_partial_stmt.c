int f(int); int g(int); int h(int, int); void v(void);
#define IF_POS(x) if ((x) > 0)
#define BEGIN {
#define END }
#define RET return
#define LOOP for (int i = 0; i < 3; i++)
int t(int a) BEGIN
    IF_POS(f(a)) RET g(a);
    LOOP a += f(i);
    RET h(a, 1);
END
