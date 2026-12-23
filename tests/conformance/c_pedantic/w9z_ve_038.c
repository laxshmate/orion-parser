struct s { int x; };enum { X = 1 + ((struct s){1}).x };
