int f(void); int g(void); int h(void);
int ge1(void) { return _Generic(f(), int: g(), default: h()); }
int ge2(void) { return _Generic(0, int: 1, long: f(), default: g()); }
int ge3(void) { return _Generic((char)0, char: ({ if (f()) 1; 2; }), default: 0); }
