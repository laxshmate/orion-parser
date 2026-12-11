int g;
enum { A = sizeof((char[]){ { "x" } }), B = _Alignof(g) };
