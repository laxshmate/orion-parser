struct msg { int n; char body[]; }; struct W { int k; struct msg m; }; struct V { struct msg m; int k; }; union X { int a; struct msg m; };
void g(void) { static struct msg h6 = { 1, { 'a' } }; }
