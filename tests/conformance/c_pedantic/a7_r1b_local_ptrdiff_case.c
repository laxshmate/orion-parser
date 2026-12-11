void f(int x) { int y[3]; switch (x) { case &y[2] - &y[0]: break; } }
