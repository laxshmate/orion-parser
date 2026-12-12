struct P { int x, y; }; union U { int a; struct { int p, q; } s; }; union V { int a; struct P s; }; struct Q { struct P p; int z; }; struct R { int a[2]; int z; };
enum { V = (union U){ 1, 2, .s = {3,4} }.s.p };
