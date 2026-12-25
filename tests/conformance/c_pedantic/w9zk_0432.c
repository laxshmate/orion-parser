enum e { A = 8 }; int f(const char *, ...) __attribute__((format(printf, (enum e)1, 2)));
