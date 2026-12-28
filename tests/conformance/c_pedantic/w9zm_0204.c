enum ee { A = 8, B = _Generic(0, enum ee: 4, default: 3) };
