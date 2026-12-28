enum t { A0 = 8 }; typedef int t; enum t { A = 8 } x __attribute__((alloc_size(sizeof(__attribute__((unused)) enum t))));
