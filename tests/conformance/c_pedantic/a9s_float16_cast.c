_Float16 a; float f1; double d; long double ld; int i; _Bool b;
void f(void) { a = f1; f1 = a; d = a; a = d; ld = a; a = ld; i = a; a = i; b = a; a = b; (void *)a; (long)a; }
