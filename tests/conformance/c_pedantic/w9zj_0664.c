int f(int x) { __asm__ volatile ("%0 %1 %%{%}" : "=&r"(x), "+m"(x) : "0"(x) : "cc"); return x; }
