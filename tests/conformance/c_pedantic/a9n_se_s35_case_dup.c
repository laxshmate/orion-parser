void f(int v) { switch (v) { case sizeof ({ long k = 0; k; }): break; case 8: break; } }
