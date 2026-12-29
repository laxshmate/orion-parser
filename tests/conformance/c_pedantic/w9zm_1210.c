typedef float V __attribute__((ext_vector_type(4))); V v; typedef int G __attribute__((vector_size(16))); G g; _Complex double cd; void h(void) { v <<= cd; }
