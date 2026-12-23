struct q { int x; struct q *n; } f(a) int a; { struct q r; r.x = a; return r; }
