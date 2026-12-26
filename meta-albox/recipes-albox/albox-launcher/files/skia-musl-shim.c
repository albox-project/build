/* rust-skia's aarch64 Skia archive is a glibc build. Its libstdc++ (GCC 11+)
 * headers read glibc's __libc_single_threaded in shared_ptr reference counts
 * (SkSLCompiler.o, SkSLProgram.o, SkStream.o, SkPngCodec.o and others); musl
 * does not define it, so the launcher would not link. 0 means "threads may
 * exist, use atomics", which is always correct, also if a C library ever
 * defines it: this definition then takes precedence. */
char __libc_single_threaded = 0;
