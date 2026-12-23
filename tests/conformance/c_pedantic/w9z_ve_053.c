union u { int a; float b; }; enum { X = ((union u){1}).b };
