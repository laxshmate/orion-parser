int a[sizeof((struct s { int a; }){ .a = ({ 1; }) })];
