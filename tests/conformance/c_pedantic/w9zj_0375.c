void f(int i) { if (__extension__ ({ __asm__("" : "=r"(i) : "4"(i)); i; }) ; }
