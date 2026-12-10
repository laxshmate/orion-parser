struct msg { int n; char body[]; }; struct W { int k; struct msg m; }; struct V { struct msg m; int k; }; union X { int a; struct msg m; };
void f(void) { struct msg h2 = { 5, "hi" }; }
