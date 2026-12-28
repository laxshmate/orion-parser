struct s { int b; }; struct z { int x : 4; __attribute__((may_alias)) int : 0 = 1; union { int a; struct s b; } *m2 : 0; };
