enum { A = ((union { float f; int i; }){ .f = 1.0f }).i };
