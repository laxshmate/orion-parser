// CLANG-FLAGS: -fgnu-keywords
struct P { int x, y; };
struct Q { struct P p[2]; int n; };
union U { struct P a; int b[3]; };
struct W { union U u; struct P q; };
/* excess lists and the items inside them */
struct P e1[1] = { { 1, 2 }, { 3, { 4, 5 } } };
int e2[1][2] = { { 1, 2, { 3 } }, { 4 } };
struct Q e3 = { { { 1, 2 }, { 3, 4 }, { 5, { 6 } } } };
int e4 = { 1, { 2, 3 } };
char e5[4] = { "abc", { 'x', 'y' } };
struct P e6 = { 1, 2, { 3, { 4 } }, 5 };
/* later brace lists replacing earlier ones */
struct Q o1 = { .p[0] = { 1, 2 }, .p = { [1] = { 7 } } };
struct Q o2 = { .p[0] = { 1, 2 }, .p[0].y = 5, .p = { [1] = { 7 } }, 9 };
struct Q o3 = { { { 1, 2 }, { 3, 4 } }, .p[1] = { 8, 9 }, .p[0] = { .x = 0 } };
int o4[2][2] = { { 1, 2 }, [0] = { 3 }, [1][1] = 4, [1] = { 5, 6 } };
char o5[2][4] = { "abc", [0] = "xy", [1] = { 'q' }, [1][2] = 'r' };
struct Q o6 = { .p[0] = { 1 }, .p[0].x = 3 };
struct Q o7 = { .p = { { 1, 2 }, { 3, 4 } }, .p[1] = { 5 }, .p[0].y = 6 };
struct W o8 = { .u.a = { 1, 2 }, .u.b = { 3 } };
struct W o9 = { .u = { .a = { 1, 2 } }, .u.b[1] = 4, .q = { 5 }, .q = { .y = 6 } };
struct Q o10 = { .p = { [0] = { 1, 2 } }, .p = { [0] = { 3 } } };
struct Q o11 = { .p[0] = { { 1 }, 2 }, .p[0].x = 3 };
struct Q o12 = { .p[0] = { 1, 2 }, .p[1] = { 3 }, .p = { { 4 } }, .n = { 5 }, .n = 6 };
int o13[3] = { [0 ... 2] = { 1 }, [1] = { 2 } };
struct P o14[2] = { [0 ... 1] = { 1, 2 }, [1].x = 3, [0] = { 4 } };
struct Q o15 = { .p[0] = { 1, 2 }, .p[0] = (struct P){ 3, 4 } };
int use(void) { return e1[0].x + e2[0][0] + e3.n + e4 + e5[0] + e6.x + o1.n + o2.n + o3.n + o4[0][0] + o5[0][0]
                       + o6.n + o7.n + o8.q.x + o9.q.y + o10.n + o11.n + o12.n + o13[0] + o14[0].x + o15.n; }
