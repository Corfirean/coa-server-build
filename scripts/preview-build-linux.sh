#!/bin/sh
# Linux counterpart of preview-build.ps1. Runs INSIDE the plugin builder image (docker/Dockerfile.plugin-builder)
# and builds the Modules Preview plugin host (worldserver + authserver) and the CoA Plugin SDK from the same build
# tree, then proves the pair: same ABI fingerprint, pinned compiler, and a sample plugin built against the SDK that
# worldserver --plugins-check loads.
#
# usage: preview-build-linux.sh <core dir> <build dir> <out dir> <toolchain image reference>
set -eu
core="$(realpath "$1")"
build="$2"
out="$3"
image="$4"
mkdir -p "$build" "$out"
build="$(realpath "$build")"
out="$(realpath "$out")"
jobs="${JOBS:-$(nproc)}"

pinned_compiler="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["linux"]["compiler"])' "$core/tools/plugin-sdk/toolchain.json")"
echo "toolchain image: $image"
echo "pinned compiler: $pinned_compiler ($(clang++ -dumpversion) here)"

cmake -S "$core" -B "$build" -G Ninja \
    -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache \
    -DCOA_PLUGIN_HOST=ON -DCOA_TOOLCHAIN_ID="$image" \
    -DAPPS_BUILD=all -DTOOLS_BUILD=none -DBUILD_TESTING=OFF \
    -DSCRIPTS=static -DMODULES=static \
    -DUSE_COREPCH=0 -DUSE_SCRIPTPCH=0 -DWITH_WARNINGS=OFF \
    -DCONF_DIR=configs -DBoost_USE_STATIC_LIBS=ON
cmake --build "$build" --target worldserver authserver -j "$jobs"

bin="$build/src/server/apps"
mkdir -p "$out/core"
for app in worldserver authserver; do
    # Debug info goes to a side file (like the .pdb on Windows); the .coapl section is allocated and stays.
    objcopy --only-keep-debug "$bin/$app" "$out/core/$app.debug"
    objcopy --strip-debug --add-gnu-debuglink="$out/core/$app.debug" "$bin/$app" "$out/core/$app"
done
readelf -p .coapl "$out/core/worldserver"
echo "exported dynamic symbols: $(nm -D --defined-only "$out/core/worldserver" | wc -l)"

python3 -I "$core/tools/plugin-sdk/export_sdk.py" "$core" "$build" "$out/sdk" --toolchain-image "$image"
python3 -I "$core/tools/plugin-sdk/verify_pair.py" "$out/core/worldserver" "$out/sdk" "$out/pair.json" \
    --core-sha "$(git -C "$core" rev-parse HEAD 2>/dev/null || echo unknown)" --expect-compiler "$pinned_compiler"

# Sample plugin against the SDK only (no core tree), then the host loads it without starting the world.
sample="$build/sdk-sample"
rm -rf "$sample"
cmake -S "$core/tools/plugin-sdk/sample" -B "$sample" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_PREFIX_PATH="$out/sdk/cmake"
cmake --build "$sample" -j "$jobs"
plugins="$build/plugins-check"
rm -rf "$plugins" && mkdir -p "$plugins"
cp "$sample/sdk-sample.so" "$plugins/sdk-sample.so"
readelf -d "$plugins/sdk-sample.so" | grep NEEDED
echo "sdk-sample|sdk-sample.so|$(sha256sum "$plugins/sdk-sample.so" | cut -d' ' -f1)|1||" > "$plugins/plugins.lock"
set +e
"$out/core/worldserver" --plugins-check "$plugins" > "$out/plugins-check.json"
status=$?
set -e
cat "$out/plugins-check.json"
if [ "$status" -ne 0 ]; then
    echo "worldserver --plugins-check failed with $status" >&2
    exit 1
fi
grep -q '"loaded (check only)' "$out/plugins-check.json"
echo "Linux plugin host pair OK"
