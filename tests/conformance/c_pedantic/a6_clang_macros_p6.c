#if __is_target_arch(x86_64) && __is_target_os(linux) && __is_target_environment(gnu) && __is_target_vendor(unknown)
int ok;
#else
#error target
#endif
