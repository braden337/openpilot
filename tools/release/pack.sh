#!/usr/bin/env bash
# builds AGNOS's setup, reset and updater for this machine into
#   OUTPUT_DIR/agnos-apps/: a standalone folder, for AGNOS
#   OUTPUT_DIR/updater: a single file, for openpilot to update AGNOS with
set -euo pipefail

OUT_DIR=$(realpath -m "${1:?usage: pack.sh OUTPUT_DIR}")
APPS="setup reset updater"

ROOT=$(realpath "$(dirname "$0")/../..")

# Build on an AGNOS builder with the native SCons environment, or supply its artifacts
# to an ARM64 Linux packager. Desktop builds retain the manual Wi-Fi setup flow.
CAMERA_DIR=${SETUP_CAMERA_DIR:-}
if [[ $(uname -m) == aarch64 && -z "$CAMERA_DIR" ]]; then
  if [[ ! -f /AGNOS || ! -c /dev/ion ]]; then
    echo "ARM64 packaging needs SETUP_CAMERA_DIR from an AGNOS /dev/ion builder" >&2
    exit 1
  fi
  suffix=$(python3 -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')
  scons -C "$ROOT" --minimal -j2 openpilot/system/camerad/setup_camera \
    "msgq_repo/msgq/_ipc$suffix" "msgq_repo/msgq/visionipc/_visionipc$suffix"
  CAMERA_DIR="$ROOT"
fi
if [[ -n "$CAMERA_DIR" ]]; then
  CAMERA_DIR=$(realpath "$CAMERA_DIR")
fi

# openpilot's deps from uv.lock, without the submodules (tinygrad, msgq, ...)
VENV=${XDG_CACHE_HOME:-$HOME/.cache}/openpilot-pack/venv
export UV_PROJECT_ENVIRONMENT="$VENV"
uv sync -q --project "$ROOT" --frozen --no-default-groups --no-install-project

# the apps use raylib's CPU renderer, which only needs libdrm
uv pip install -q --python "$VENV" comma-deps-raylib==6.0.0.1.post112 \
  Nuitka==4.3.5 ordered-set==4.1.0 patchelf==0.17.2.4
export PATH="$VENV/bin:$PATH"

# build from a clean copy, without scons outputs
# materialize data aliases so onefile cleanup does not encounter dangling links
SRC=$(mktemp -d)
trap 'rm -rf "$SRC"' EXIT
tar -h -C "$ROOT" -cf - --exclude=__pycache__ --exclude='*.so' --exclude=openpilot/cereal/gen \
  --exclude=openpilot/system/camerad/setup_camera \
  --exclude=openpilot/selfdrive/assets/training --exclude=openpilot/selfdrive/modeld/models \
  --exclude=openpilot/common/hardware/comma/updater \
  openpilot opendbc_repo/opendbc | tar -C "$SRC" -xf -
cd "$SRC"
export PYTHONPATH="$SRC:$SRC/opendbc_repo"

# raylib picks its backend at runtime. the comma one is only in arm64 wheels
RAYLIB=$(python -c "import importlib.util, os; print(os.path.dirname(importlib.util.find_spec('raylib_nb').origin))")
BACKENDS=(--include-module=raylib_nb._raylib_headless)
if compgen -G "$RAYLIB/_raylib_comma.*so" > /dev/null; then
  # ship libdrm instead of using the OS's
  LIBDRM=$(ldconfig -p | awk '/libdrm.so.2 /{print $NF; exit}')
  BACKENDS+=(--include-module=raylib_nb._raylib_comma "--include-data-files=$LIBDRM=raylib_nb/libdrm.so.2")
fi

if [[ -n "$CAMERA_DIR" ]]; then
  # Use only the matching nanobind modules. Never inherit an installed msgq or PYTHONPATH.
  suffix=$(python -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')
  mkdir -p msgq/visionipc
  for file in __init__.py "_ipc$suffix" visionipc/__init__.py "visionipc/_visionipc$suffix"; do
    cp "$CAMERA_DIR/msgq_repo/msgq/$file" "msgq/$file"
  done
  install -m 755 "$CAMERA_DIR/openpilot/system/camerad/setup_camera" "$SRC/setup_camera"
  for binary in setup_camera "msgq/_ipc$suffix" "msgq/visionipc/_visionipc$suffix"; do
    patchelf --remove-rpath "$binary"
    strip --strip-unneeded "$binary"
  done
  python -c 'from msgq.visionipc import VisionIpcClient'
  BACKENDS+=(--include-module=msgq._ipc --include-module=msgq.visionipc._visionipc)
else
  BACKENDS+=(--nofollow-import-to=msgq)
fi

MAINS=()
for app in $APPS; do
  MAINS+=("--main=openpilot/system/ui/$app.py")
done
DATA=(--include-data-files=openpilot/selfdrive/assets/emoji.npz=openpilot/selfdrive/assets/emoji.npz)
for ext in png ttf otf fnt json capnp mo po; do
  DATA+=("--include-package-data=openpilot:*.$ext" "--include-package-data=opendbc.car:*.$ext")
done

# A single level-22 zstd worker can exhaust memory on a 3X running the UI.
# Low-memory mode uses single-threaded level-3 compression for the updater.
if [[ $(uname -m) == aarch64 ]]; then
  BACKENDS+=(--low-memory)
fi
JOBS=$(awk -v cpus="$(nproc)" '/MemAvailable/ { jobs = int($2 / 1500000); print (jobs < 1 ? 1 : (jobs > cpus ? cpus : jobs)) }' /proc/meminfo)

# pycapnp's compiled extension imports asyncio, which nuitka can't see
# each launch unpacks separately in /data; AGNOS's /home and /tmp are too small
python -m nuitka --onefile '--onefile-tempdir-spec=/data/tmp/agnos-apps_{PID}_{TIME_US}_{RANDOM}' "${MAINS[@]}" \
  --jobs="$JOBS" --lto=no --python-flag=isolated "${BACKENDS[@]}" --include-module=asyncio \
  "${DATA[@]}" \
  --output-dir="$SRC/build" --output-filename=agnos-apps

DIST="$OUT_DIR/agnos-apps"
mkdir -p "$OUT_DIR"
rm -rf "$DIST"
mv "$SRC/build/setup.dist" "$DIST"
mv "$DIST/agnos-apps.bin" "$DIST/agnos-apps"
cp "$SRC/build/agnos-apps" "$OUT_DIR/updater"
# debug symbols are most of the libraries' size
find "$DIST" -name '*.so*' -type f -exec strip --strip-unneeded {} +

if [[ -n "$CAMERA_DIR" ]]; then
  # First-boot images need the same networkd protocol as this UI, before openpilot is installed.
  # The image starts the daemon as a separate service, never from the headless smoke test.
  install -m 644 "$SRC/openpilot/system/networkd.py" "$DIST/networkd.py"
  python -IB -c 'import runpy, sys; assert callable(runpy.run_path(sys.argv[1])["main"])' "$DIST/networkd.py"
  install -m 755 "$SRC/setup_camera" "$DIST/setup_camera"
  env -i DISABLE_ROAD=1 DISABLE_WIDE_ROAD=1 "$DIST/setup_camera" --check
fi

for app in $APPS; do
  ln -sfn agnos-apps "$DIST/$app"

  if [[ "$app" == setup && -n "$CAMERA_DIR" ]]; then
    (cd / && env -i RAYLIB_BACKEND=headless LC_ALL=C HOME="$SRC" timeout 15 "$DIST/setup" --check-qr)
  fi

  # smoke test, without the build's python
  status=0
  env -i RAYLIB_BACKEND=headless LC_ALL=C HOME="$SRC" timeout 10 "$DIST/$app" /bin/false /nonexistent > "$SRC/$app.log" 2>&1 || status=$?
  if [ "$status" -ne 124 ]; then
    cat "$SRC/$app.log"
    echo "$app exited with $status" >&2
    exit 1
  fi
done
echo "built $APPS in $DIST, and $OUT_DIR/updater"
