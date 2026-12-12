int f(int p) { return (p ?: ({ int q = 1; q; })) ?: ({ 4; }); }
