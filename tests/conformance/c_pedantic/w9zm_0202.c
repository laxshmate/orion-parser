enum ee { A = 8, B = _Generic((enum ee *)0, enum ee *: 4) };
