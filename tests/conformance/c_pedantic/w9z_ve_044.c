struct s { int x[2]; };enum { X = ((struct s){1}).x[0] };
