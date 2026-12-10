// MACROS: USE_DLL
/* audit4 item C: an error inside a macro expansion is placed where the macro is invoked (clang's getFileLoc),
   by the entry point and by a fresh analysis alike */
#ifdef USE_DLL
#  define EXPORTED extern __declspec(dllimport)
#else
#  define EXPORTED extern
#endif

EXPORTED int version(void);

int use(void)
{
    return version();
}
