int t(int p) { return p ?: ({ int x = 1; x; }) ?: ({ 2; }); }
