#!/bin/sh
# Runs inside the plugin builder image and proves the mechanics the Linux plugin host relies on, without the core:
#   - a statically linked host executable exports its symbols (--export-dynamic) including one from a static archive
#     that nothing in the host references (forced in with --undefined, the Linux stand-in for the Windows .def);
#   - a plugin .so built with undefined references to those symbols loads with dlopen(RTLD_NOW|RTLD_LOCAL|RTLD_NODELETE)
#     and resolves them against the executable;
#   - an allocated ".coapl" section survives strip and can be read back with readelf;
#   - C++ typeinfo and exceptions cross the boundary (libstdc++ compares type names).
# Usage: plugin-builder-selftest.sh <empty work dir>
set -eu
work="${1:?work dir}"
mkdir -p "$work"
cd "$work"

cat > forced.cpp <<'EOF'
// Lives in a static archive and is referenced by no host object: only --undefined keeps it in the executable.
extern "C" int coa_forced_symbol() { return 42; }
EOF

cat > api.h <<'EOF'
#pragma once
#include <stdexcept>
struct HostError : std::runtime_error { using std::runtime_error::runtime_error; };
struct Service { virtual ~Service() = default; virtual int Value() const = 0; };
int HostAdd(int a, int b);
Service& HostService();
void HostThrow();
EOF

cat > host.cpp <<'EOF'
#include "api.h"
#include <dlfcn.h>
#include <cstdio>
#include <cstring>
struct RealService : Service { int Value() const override { return 7; } };
int HostAdd(int a, int b) { return a + b; }
Service& HostService() { static RealService s; return s; }
void HostThrow() { throw HostError("from host"); }
extern "C" __attribute__((section(".coapl"), used, retain)) char const CoaHostAbiSection[] = "COAPLUGIN1|worldserver|selftest";
using Query = int (*)();
int main(int argc, char** argv)
{
    if (argc < 2) return 2;
    void* h = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL | RTLD_NODELETE);
    if (!h) { std::fprintf(stderr, "dlopen: %s\n", dlerror()); return 3; }
    void* self = dlopen(nullptr, RTLD_NOW);
    if (!dlsym(self, "coa_forced_symbol")) { std::fprintf(stderr, "forced symbol not exported\n"); return 4; }
    auto q = reinterpret_cast<Query>(dlsym(h, "CoaPluginQuery"));
    if (!q) { std::fprintf(stderr, "no CoaPluginQuery\n"); return 5; }
    int r = q();
    std::printf("plugin returned %d\n", r);
    return r == 42 + 3 + 7 + 1 ? 0 : 6;
}
EOF

cat > plugin.cpp <<'EOF'
#include "api.h"
extern "C" int coa_forced_symbol();
extern "C" __attribute__((section(".coapl"), used, retain)) char const CoaPluginAbiSection[] = "COAPLUGIN1|selftest|selftest";
extern "C" __attribute__((visibility("default"))) int CoaPluginQuery()
{
    int caught = 0;
    try { HostThrow(); } catch (HostError const&) { caught = 1; }
    return coa_forced_symbol() + HostAdd(1, 2) + HostService().Value() + caught;
}
EOF

clang++ -std=c++20 -O2 -c forced.cpp -o forced.o
ar rcs libforced.a forced.o
clang++ -std=c++20 -O2 host.cpp -o host -Wl,--export-dynamic -Wl,--undefined=coa_forced_symbol -L. -lforced -ldl
clang++ -std=c++20 -O2 -fPIC -shared plugin.cpp -o plugin.so -Wl,-z,now -Wl,-z,noexecstack -Wl,--as-needed
strip --strip-unneeded plugin.so
strip host

readelf -p .coapl plugin.so | grep -q 'COAPLUGIN1|selftest' || { echo ".coapl lost in plugin"; exit 7; }
readelf -p .coapl host | grep -q 'COAPLUGIN1|worldserver' || { echo ".coapl lost in host"; exit 8; }
readelf -d plugin.so | grep NEEDED
if readelf -d plugin.so | grep -Eq 'RPATH|RUNPATH|TEXTREL'; then echo "unexpected RPATH/TEXTREL"; exit 9; fi
./host "$PWD/plugin.so"
echo "plugin builder self-test passed"
