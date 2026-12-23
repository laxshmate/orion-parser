int f(a, b) enum { A, B } a; int b[B]; { return a == A ? b[0] : B; }
