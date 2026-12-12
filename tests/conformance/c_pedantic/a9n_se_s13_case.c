void f(int v) { switch (v) { case sizeof ({ char k = 0; k; }): break; case 1: break; } }
