struct msg { int n; char body[]; }; struct W { int k; struct msg m; }; struct V { struct msg m; int k; }; union X { int a; struct msg m; };
struct msg h5 = { .body = "x" };
