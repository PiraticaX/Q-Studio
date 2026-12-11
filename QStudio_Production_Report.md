# Q-Studio by QIRIS — "The Quantum Era Begins Here": production report

**Status: review master, not the release master.** The picture, sync, captions, cutdowns and mix are complete and verified by measurement. Two dependencies are missing before public release:

- **A professional narrator.** The film carries a timed *guide* voice from CMU Flite.
- **An auditioned, professionally voiced score.** The current score is an original composition rendered with a General-MIDI SoundFont plus synthesis.

The exact replacement procedure is in `PRODUCTION_STATUS.md`. No picture re-render is needed for either.

## Deliverables

| File | Spec |
|---|---|
| `QStudio_Launch_120s_4K.mp4` | 3840×2160, 24 fps, 2880 frames, H.264 High, BT.709, AAC 320 kb/s 48 kHz stereo, −14 LUFS |
| `QStudio_Launch_120s_Captioned.mp4` | Same, with captions burned in (Inter, Bone on Carbon) |
| `QStudio_Launch_60s.mp4` / `_30s` / `_15s` | 4K cutdowns from exact frame ranges. Audio is re-mixed from the buses: narration phrases are included only when complete, and music is crossfaded at cuts |
| `QStudio_Launch_Vertical_9x16.mp4` | 1080×1920, 30 s. The film is letterboxed (not cropped) under an official-mark header, with burned captions |
| `QStudio_Voiceover.wav` | Guide narration, 48 kHz / 24-bit, timed to picture |
| `QStudio_Music_Master.wav` | Score without narration or sound effects, 48 kHz / 24-bit, −16 LUFS |
| `QStudio_Sound_Design.wav` | Sound effects only, 48 kHz / 24-bit |
| `QStudio_Subtitles.srt` / `.vtt` | 28 cues, exact script wording, ≤ 2 lines × 42 characters |
| `QStudio_Quality_Control.md` | Automated QC results plus the manual items |

Additional outputs:
- Stems for percussion, orchestra, synth and impacts are in `audio/stems/`.
- Per-scene clips are in `scenes/`.
- The mezzanine is `renders/QStudio_Launch_120s_Mezzanine.mov` (H.264 4:2:2 10-bit, CRF 8).
- The lossless frames are in `renders/frames/`.

## How it was made

1. **Product evidence first.**
   - The running app was used with a sanitized demo account, and the execution pipeline was verified.
   - Six algorithm runs, the IDE run, the designer run, and the ideal and noisy lab runs all `succeeded`.
   - 151 real 4K UI captures were then taken with Playwright.
   - No screen was mocked and no displayed result was altered.
2. **Science from the engine.**
   - Every procedural visualisation is driven by `qstudio_quantum` output:
     - the four-qubit circuit (H, CX, RY(π/3), CX, measure)
     - its statevector, reduced Bloch vectors and density matrix
     - interference, and ideal vs noisy distributions
   - The film's 1,024-shot counts (seed 2026) and its TVD of 0.10986 equal the values the product displays in the captures.
3. **Deterministic rendering.** A canvas renderer in headless Chromium draws each frame as a pure function of its index, at native 3840×2160. All 2880 frames render in about 5 minutes on 2 cores.
4. **Sound locked to picture.**
   - Sound effects come from the same timeline constants as the picture: gate clicks, typing, simulation start and complete, data ticks, whooshes, relay clicks at 1.5 s and 118 s.
   - Music cues follow the brief: silence → relay → 72 BPM pulse → 80 → 93.3 → reveal impact at 26 s → 96 → 120 BPM features → dropout at 90 s → stop at 100.6 s → final impact at 101 s → D-major resolution at 112 s → click at 118 s → silence.
5. **Mix.**
   - Ducking uses automation plus a presence-band dip.
   - Loudness was measured with an in-repo BS.1770-4 meter and cross-checked with FFmpeg ebur128.
   - A look-ahead limiter holds true peak ≤ −1 dBTP.

## Honesty labels in the film

- Every product shot carries **REAL CAPTURE · Q-STUDIO 1.0.0 · SIMULATOR**. Typing that is time-compressed adds **ACCELERATED**.
- Algorithm cards say **EDUCATIONAL DEMONSTRATION · SIMULATED**. Shor is labelled "compiled for N = 15 only".
- The noise model is labelled **synthetic**, and the comparison is labelled **simulated, not hardware**.
- There are no claims of quantum advantage, "first" or "only".

## Known deviations

These are listed in full in PRODUCTION_STATUS.md:
- No photoreal 3-D or human performers. Scene 9 uses role-labelled product panels instead.
- Product status colours and syntax highlighting appear, unaltered, in the real captures.
- The public end-card attribution should use: `QIRIS Private Limited Powered by Aion-IA : A Quantum Research Company`.
