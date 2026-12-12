typedef long long v2ll __attribute__((vector_size(16)));
int g;
v2ll v = (v2ll){ (long long)&g, 0 };
