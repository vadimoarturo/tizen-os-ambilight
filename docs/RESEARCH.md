# Screen Capture Research — Samsung Tizen TV

## Goal
Obtain approximate edge colors from the screen (for ambilight) programmatically, from inside the TV, without external devices. No full image needed.

## Display architecture
- Platform: Samsung SDP (not Exynos), Tizen 9.0
- DRM: 3 cards (`/dev/dri/card0..2`), single connector `card0-LVDS-1` (internal panel)
- No writeback connector, no `/dev/fb*`
- V4L2: MFC decoders (video10-14), HDMI inputs (video20-22,24), scaler/encoder (video30-33,40), JPEG (video50), tuner (video60-63)
- Video layer in secure memory (TrustZone TZASC)

## Working solution: libvideoenhance.so (HW PPI)

### How we found it
Decompiled Hue Sync (.NET DLLs: HueSyncService.dll, HueSync.dll) and discovered:
- Hue Sync uses the `Tizen.TV.System.ContentAnalysis` API
- This API wraps `libvideoenhance.so` (HW capture) and `libcapi-video-capture.so` (SW capture)
- HW capture uses PPI (Pixel Processing Interface) — direct hardware access to the video processor

### API (3 functions in libvideoenhance.so)

```c
// 1. Query HW capabilities
int ppi_ve_get_rgb_measure_condition(VEPPIRgbMeasureInfo_t *info);
// Returns: measureBlockCnt (blocks per cycle), measureBlockWidth/Height,
//          measureFullWidth/Height (3840x2160), measureDelay (20ms)

// 2. Set measurement position
int ppi_ve_set_rgb_measure_position(int idx, int x, int y);

// 3. Read average RGB at position
int ppi_ve_get_rgb_measure_pixel(int idx, VEPPIRgbMeasure_t *rgb);
// Returns: mean_R, mean_G, mean_B — 10-bit (0-1023)
```

Alternative symbol names: `ve_get_rgb_measure_condition`, `ve_set_rgb_measure_position`, `ve_get_rgb_measure_pixel`.

### Data structures

```c
struct VEPPIRgbMeasureInfo_t {
    int measureBlockCnt;    // blocks per cycle (2 on our TV)
    int measureBlockWidth;  // block width (16)
    int measureBlockHeight; // block height (16)
    int measureDelay;       // delay between set and get (20ms)
    int measureFullWidth;   // full screen width (3840)
    int measureFullHeight;  // full screen height (2160)
};

struct VEPPIRgbMeasure_t {
    int mean_R, mean_G, mean_B; // average RGB within the block, 10-bit (0-1023)
    int lowInputLagOnOff;
};
```

### First prototype

```
[libvideoenhance.so] — hardware PPI in the video processor
        | dlopen + P/Invoke
[Our service (Capture.cs)] — .NET Tizen service
  - Places 50 sample points along edges (16 top + 9 right + 16 bottom + 9 left)
  - Reads 2 points per cycle (blocksPerCycle=2), 20ms per cycle
  - 25 cycles x 20ms = 500ms per frame ~ 2 FPS
  - Sends RGB data via UDP
        | UDP
[server.py] — desktop GUI ambilight visualization
```

The current version samples 14 points (4 per horizontal edge, 3 per vertical) for ~7 FPS and lets the ESP32 interpolate between them — see [ARCHITECTURE.md](ARCHITECTURE.md#capture-pipeline-capturecs).

### Hardware availability

There are two distinct failure modes. Missing exports prevent the service from calling
the measurement API at all; available exports can still report unavailable hardware.
On a Q6F (Q4 Lite processor), `ppi_ve_get_rgb_measure_condition` exists but returns an
error ([#2](https://github.com/exzos28/tizen-os-ambilight/issues/2)). A software fallback
through `libcapi-video-capture.so` was looked at and is blocked for now: on that TV the
library is present but fails to load from a service app, and it only exports C++
`VideoCapture` methods, which would need a native C shim rather than P/Invoke.

The UE50AU9000UXRU (2021, Tizen 6.0, firmware `T-NKLADEUC-2330.2, BT-S`) reports
`failure=symbols` with app/service 1.4.2: all three operations are missing after trying
the `ppi_ve_`, `ve_` and `cs_ve_` aliases
([#54](https://github.com/exzos28/tizen-os-ambilight/issues/54)). This is not a measurement
call returning a hardware error. No alternative ABI or working capture backend has been
verified for this model. Use
[`capture_exports.py`](../tools/README.md#capture_exportspy--inspect-native-capture-exports)
on readable library copies to inspect exports and dependencies; candidate signatures
still need verification before adding aliases.

#### AU9000 file inspection (2026-12-05)

Read-only SDB file transfer from the reported UE50AU9000UXRU confirmed Tizen 6.0,
ARMv7 and `intershell_support:disabled`, but `filesync_support:pushpull`. A Linux
shell was not needed to obtain the libraries. `/etc/tizen-release` reports
`BUILD_ID=T-NKLADEUC-REL-202609250627`.

| File on TV | Size (bytes) | SHA-256 |
|---|---:|---|
| `/usr/lib/libvideoenhance.so` | 19796 | `90d9cf13fa7c935d7cc87589b605043d2c6732fead8b0f33958b3cfa6c7932bd` |
| `/usr/lib/libave.so` | 200552 | `ea10699dfffe3adc370ecaf14bdc7436c67b14df2c00311da3eb8cce189aa4da` |
| `/usr/lib/libcapi-video-capture.so` | 13840 | `8a185660b967b18829ffbe53ad77eaaa09276c59e56581ee5f31f555573b9931` |
| `/usr/lib/libvideo-capture.so.0` | 24104 | `d994127de71e853624ba47f6852ce3a74a926d6321a021dac3ea88b07dce3483` |

The copied `libvideoenhance.so` has none of the nine known RGB measurement aliases
in its defined dynamic exports. It contains a runtime path to `/usr/lib/libave.so`,
which also has none of those aliases. This confirms the reported symbol failure;
adding another library path alone does not provide the existing API.

There is a separate candidate for further investigation: `libcapi-video-capture.so`
exports C++ `VideoCapture` methods and depends on `libvideo-capture.so.0`. On this
firmware the latter **also exports C entry points**, including
`secvideo_api_capture_screen`, `secvideo_api_capture_screen_video_only`,
`secvideo_api_capture_video_main` and `secvideo_api_capture_is_protect`. Its runtime
implementation path is `/usr/lib/libvideo-capture-impl-sec.so`, which was readable
too. These are capture operations, not drop-in aliases for RGB block measurement.
File inspection alone does not establish that the libraries load in an ordinary
service, that the device nodes are accessible to it, or that frames can be read.

A separate diagnostic service targeting `tizen60` was installed and executed on
the TV through the official SDB and Tizen Core CLI. With the SDK's default Tizen
**Public** distributor certificate, on runtime .NET `3.1.3`:

- `dlopen(RTLD_NOW)` succeeds for `libvideoenhance.so`, `libave.so`,
  `libvideo-capture.so.0` and `libcapi-video-capture.so`.
- The first two expose none of the nine known RGB measurement aliases at runtime.
- `secvideo_api_capture_is_protect(int*)` resolves through `libvideo-capture.so.0`
  and returns `-95`. Its output value is not a successful protection-status result.
- Loading `libvideo-capture-impl-sec.so` fails with
  `libtzcapturec.so: cannot open shared object file: Operation not permitted`.

The probe was then re-signed with a newly provisioned **Samsung Partner** certificate
bound to this TV's DUID, installed and executed again. The same calls produced an
identical report, including return code `-95` and the `libtzcapturec.so` loading denial.
The probe declared `http://developer.samsung.com/privilege/contentanalysis` in both runs.
See the [runtime report](research/au9000-runtime.json). The SDK's legacy Tizen Partner
signer was also tried separately; installation was rejected with `[118, -12]`,
`Invalid certificate chain`. That failed installation is distinct from the successful
Samsung Partner test.

No frame-capture functions or screen-lock functions were invoked. These results
demonstrate a loading/permission obstacle under both tested signing profiles, not
absence of capture hardware. Full capture ABI validation and an accessible capture
backend remain open before implementing a fallback. No root access, firmware changes
or changes to the installed Ambilight package were used.

### Measured TV parameters
- Resolution: 3840x2160 (4K)
- Measurement block: 16x16 pixels
- Blocks per cycle: 2
- Delay: 20ms
- Privilege: `http://developer.samsung.com/privilege/contentanalysis` (Samsung partner)

## Hue Sync internals (decompiled)

### Hue Sync Service (package: 2hy8Y93qcx)
- Path: `/opt/usr/apps/2hy8Y93qcx/`
- Type: .NET Tizen service-application, on-boot=true
- DLLs: `HueSyncService.dll`, `EDK.dll` (Hue Entertainment SDK), `Common.dll`, `ClipV2.dll`, `HueStreamClient.dll`
- Uses `Tizen.TV.System.ContentAnalysis` for capture (not DataControl as initially assumed)
- DataControl is used only for state/settings exchange with tvsensor-iot-service

Key privileges:
- `http://developer.samsung.com/privilege/contentanalysis` — Samsung partner API
- `http://developer.samsung.com/privilege/contentsinfo`

ContentAnalysis wrapper location: `/usr/share/dotnet.tizen/framework/Tizen.TV.System.ContentAnalysis.dll`

### tvsensor-iot-service (Samsung native service)
- Path: `/opt/usr/apps/com.samsung.tv.tvsensor-iot-service/bin/tvsensor-iot-service`
- Type: native C++ binary, runs as `owner`
- Captures via MDE Framework, forwards to Hue Sync via DataControl

Dependencies:
- `libcapi-mde-framework-tv.so` — Media Display Engine Framework
- `libcapi-screen.so.0` — Screen API
- `libcapi-media-camera.so.0` — Camera API
- `libdata-control.so.0` — DataControl (IPC with Hue Sync)

### MDE Framework
```
[mde-framework] PID 3693
  - Central IPC hub (pub/sub via MDEF protocol)
  - Plugins: /usr/lib/mde-framework/libmde-service-*.so
  - Services: camera.videocapture, camera.imagecapture, etc.
```

## Rejected approaches

### MDEF Protocol Client
`libcapi-mde-framework-tv.so` — protocol_create returns handle=0, subscribe returns error 3.
Library contains mdef_service_* (for providers) but no notification callback for clients.

### DataControl (impersonating Hue Sync)
Requires app ID `com.lighting.HueSyncService` + package `2hy8Y93qcx`. Author certificate mismatch blocks installation. tvsensor-iot-service hardcodes the Hue Sync app ID for data_control_map_set.

### DRM/KMS planes
Secure video plane is inaccessible — TrustZone hardware protection. Non-secure planes only contain the UI overlay.

### HDMI splitter
No external source — content comes from built-in TV apps.

### screen-analysis ecosystem (AI/CV)
Services like `screen-analysis-service-manager`, `subtitle-recog-service` etc. are AI consumers — they receive images, not capture them.

### CVE-2025-4632
Path traversal in Samsung MagicINFO 9 Server (digital signage). Unrelated to Tizen OS.

## TV internals

```
/dev/dri/card0, card1, card2
/dev/video10-14    — sdp-mfc-dec
/dev/video20-22,24 — sdp-hdmi, inputs
/dev/video28       — hdmi_switch
/dev/video30-33    — sdp-hen-enc
/dev/video40       — unknown
/dev/video50-51    — sdp-jpeg, sdp-dvde-dec
/dev/video60-63    — TZTV TUNER

D-Bus (system):
  screend.message, screend.powercontrol
  com.samsung.TVService.Signal.tvs1.*

vconf:
  memory/screen_analysis/state = 0
  memory/tdm_video/playback_info_scaler_0..3
```
