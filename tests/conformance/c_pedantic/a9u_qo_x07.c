enum { A = ((union { int i; short s; }){ .i = 1 }).s };
