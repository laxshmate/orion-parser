struct S { int a : sizeof((char[]){ { "x" } }); int b : 0b11; };
