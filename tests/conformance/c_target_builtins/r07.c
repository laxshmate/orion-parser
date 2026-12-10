typedef long long v2di __attribute__((vector_size(16))); long long f(v2di v){ return __builtin_neon_vgetq_lane_i64(v, 1); }
