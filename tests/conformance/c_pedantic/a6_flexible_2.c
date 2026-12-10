struct msg { int n; char body[]; }; struct W { int k; struct msg m; }; struct V { struct msg m; int k; }; union X { int a; struct msg m; };
static struct msg h1 = { 5, "hello" };
