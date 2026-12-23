struct s { int x; };enum { X = (((struct s){1})).x };
