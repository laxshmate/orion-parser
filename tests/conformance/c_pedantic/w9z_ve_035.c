typedef int V __attribute__((vector_size(16)));enum { X = 1+(((V){1,2,3,4}))[0] };
