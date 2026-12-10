union num { int i; float f; };
union num as_num(int x) { return (union num)x; }
