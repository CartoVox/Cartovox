# Optional local Metal bridge

CPU float64 remains the default. Metal accelerates spherical smoothing used by
hillslope erosion/climate mixing, and regular spherical hillshade used by maps.
It uses float32 and is experimental; it does not promise identical saved worlds.

Build on macOS into a new destination:

```sh
python3 -m scripts.build_gpu --output /tmp/cartovox-metal-new.dylib
CARTOVOX_METAL_LIBRARY=/tmp/cartovox-metal-new.dylib python3 -m scripts.benchmark_gpu --output /tmp/cartovox-gpu-new
ATLAS_METAL_TESTS=1 CARTOVOX_METAL_LIBRARY=/tmp/cartovox-metal-new.dylib python3 -m pytest -q tests/test_gpu_acceleration.py
```

To include it in a local source app/frozen build, explicitly build or copy the
verified bridge to `native/atlas_metal/libcartovox_metal.dylib` (ignored binary).
The spec includes it as a binary so PyInstaller signs it with the app. The build
sets the application's minimum macOS target. No compiler runs during startup.
Settings → Creation defaults → GPU acceleration persists an opt-in machine
choice. `CARTOVOX_GPU=metal` is a session override; `cpu` is the fallback/default.
Other platforms or absent devices/bridges use CPU and retain the selection UI.

Fields below 262,144 cells, including the 720 × 360 Low memory generation grid,
stay on CPU. Non-finite/oversized/extreme-valued fields, unsupported parameters,
variable projection metrics and precomputed slopes also stay on CPU. On first
use of each eligible kernel/shape/settings tuple, three CPU/Metal measurements
check relative/absolute tolerances (3e-6/2e-4) and require a 25% timing margin.
Timing includes conversion, buffers and completion. Slower, inaccurate, failed
or non-finite kernels fall back to the unchanged CPU implementation. Decisions
are bounded and reset when the machine choice changes. The check is diagnostic
validation at a representative call, not proof of whole-world scientific parity.

The kernels wrap longitude and reflect/half-turn at poles, with fast math off.
Per-call buffers are independent; ping-pong passes use ordered tracked buffers
and wait for completion before returning. Input arrays are copied and unchanged.
Warm measurements and source/binary hashes are in
[`docs/scientific-evidence/gpu-2026-10-05/kernels.json`](../../docs/scientific-evidence/gpu-2026-10-05/kernels.json).
These are kernel timings on one M5 Pro; whole-world speedup, signed/frozen
acceptance, minimum-OS execution and Windows/Linux GPU results remain unclaimed.

Apple's [GPU compute guide](https://developer.apple.com/documentation/metal/performing-calculations-on-a-gpu)
describes the shared buffers, compute pipelines, dispatch and completion model.
