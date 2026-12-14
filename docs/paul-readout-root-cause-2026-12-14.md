# Paul Qblox readout investigation — 14 December 2026

Branch: `eo-2qgates-paul-calibration`. Source: Paul's shared `sinq9` at
`qiboteam/qibolab_platforms_nqch`, `qblox-demo` commit
`5216d5693a7495b53d6b81c32d59921ed9230aa2`. The shared `platform.py`,
`parameters.json`, and `calibration.json` matched our pinned copies byte for
byte. Hardware jobs ran on `nqch-login` under the
`elis_qblox_readout_debug` reservation. No CZ pulse or QEC notebook ran.

## Plain-language result

We found **two mistakes in our translation of Paul's calibration**:

1. Our backend turned on five delay-compensation filter stages on QRC drive
   outputs. Paul's installed QiboLab leaves those stages off. The drive pulse
   was therefore mistimed relative to readout. With only this difference
   removed, q2 and q3 recovered the expected pattern: zero and two X pulses
   measured alike; one X measured differently.
2. Our backend multiplied saved flux offsets by `2.5 / sqrt(2)` volts, copied
   from an older QiboLab version. Paul's installed QiboLab uses `2.5` volts.
   For q4, that meant our backend applied **0.106 V** where QiboLab applied
   **0.150 V**. With both timing and offset corrected, q4 also recovered the
   zero/one/two-X pattern.

These fixes are now in the Paul feature branch's `configs/qibolab` converter.
The Carlo safety branch, its configuration, and its `.venv` were untouched.

There is **one remaining blocker**. A full Cluster reset can rotate the no-X
readout signal between acquisitions. This happens even when no X pulse is
requested and no user-readable setting changes. It also appeared between
separate QiboLab runs using Paul's installed environment. The exact internal
phase mechanism is not identified; the observed trigger is repeated full
reset. Our normal readout procedure currently resets before every reference,
verification, and circuit. It can therefore fit a good line, then apply it to
an IQ cloud that has moved. The safety check correctly stops that run.

![No-X-only reset control](figures/paul_readout_reset_control.png)

![Before and after calibration reconciliation](figures/paul_readout_fix_controls.png)

![The q3 SSRO fit and failed verification](figures/paul_readout_ssro_reset_failure.png)

The first figure shows four separate **no-X** acquisitions per panel. Reducing
resets held the IQ position stable; repeating full resets sometimes moved it.
The second figure compares zero, one, and two requested X pulses with and
without the two configuration corrections. The third shows the actual q3
classification line: it separates the first no-X and X clouds, but the next
no-X cloud moves across that same line after a reset.

## Evidence and controls

| Control | Jobs | Result |
| --- | --- | --- |
| Repeated no-X, full reset | `71980` q3, `71984` q4, `71993` q4 same connection | IQ center jumped without any X. Same connection did not prevent it. |
| Repeated no-X, no reset | `71990` q3, `71991` q4 | IQ center stayed in one region while settings were reapplied. |
| Original backend, zero/one/two X | `71997` q2, `71994` q3, `71995` q4 | All three requests occupied the same IQ region. |
| Paul's QiboLab, same platform files | `71998` q3, `71999` q4 | No-X and X clearly separated. `72005` showed two no-X sequences did **not** create a false difference. `72008` showed q3 X alone also moved the IQ result. |
| Backend with QRC delay disabled only | `72010` q3, `72012` q2, `72011` q4 | q2/q3 recovered zero/one/two-X parity. q4 X response remained weak. |
| Backend with QRC delay disabled and current QCM offset scale | `72016` q4 | q4 zero and two X agreed; one X moved near the origin, matching QiboLab behavior. |
| Corrected Paul branch, no repeated reset | `72019` q2, `72017` q3, `72018` q4 | Zero/one/two-X pattern reproduced using production converter settings. |
| Normal q3 fit and verification, with reset before each acquisition | `72020` | Fit separation was 5.41 standard deviations; fitted X population was 0.93. After the next reset, no-X mean moved from `(-26.18, -35.49)` to `(-31.21, +31.25)`. The classifier labelled **0%** of verification no-X shots as 0, so the hardware gate failed and stopped. |

The q2/q3/q4 control programs were generated from Qibo circuits, compiled to
Q1ASM, and vendor dummy-assembled before hardware execution. A two-X control
contained two actual drive `play` instructions. Readback of the settings
applied by the backend did not show a requested-setting change across the
no-X jump. QiboLab and our backend used the same drive waveforms, drive/readout
frequencies, and saved pulse amplitudes in the compared q3 run. Tests that
changed only sequencer indices or moved synchronization into each shot did not
restore X contrast. The QRC delay and QCM offset controls did.

The corrected Paul converter and its focused offline tests are in
`src/qblox_backend/configuration/qibolab.py` and
`tests/test_paul_offline.py`. The production backend still resets for every
separate circuit; the diagnostic no-reset runner was used only to isolate the
phase issue. The original fast-reset/Carlo branch remains a separate workflow.

## What remains before QEC hardware runs

Keep a single Cluster session through each qubit's no-X and X references,
boundary fit, independent verification, and the circuit that consumes that
boundary. Avoid another full reset between those steps; if a reset is needed,
repeat the calibration and verification. Check every measured qubit, including
q9 for the q3–q4–q9 notebooks. Only after those checks pass should the
q3–q4/q4–q9 CZ screening and the eligible QEC notebooks resume. The
five-qubit repetition code still lacks the required connected CZ graph.

## Message for Paul and Carlo

> Hi Paul and Carlo — we traced our failed no-X/X readout check to two
> differences between our backend and Paul's installed QiboLab, using the
> same `sinq9` platform files at commit `5216d569`. Our backend enabled QRC
> drive delay-compensation filters that QiboLab leaves off, and used an older
> QCM flux-offset factor (`2.5/sqrt(2)` instead of `2.5`). q4 was at 0.106 V
> rather than 0.150 V. With those corrected, q2, q3, and q4 now show the
> expected 0-X / 1-X / 2-X IQ pattern. See the before/after plot.
>
> A separate readout-reference issue remains: a full Cluster reset sometimes
> rotates the no-X IQ cloud by about a quarter turn. This occurred with no X
> pulse, and we also saw it across separate QiboLab runs. Our current backend
> resets before each reference and verification. On q3, a fit separated the
> first references by 5.41 sigma, but the next reset moved the no-X cloud and
> verification classified every no-X shot incorrectly. See the reset-control
> and SSRO-failure plots. We stopped before CZ or notebook hardware runs.
>
> Do you know whether this reset-dependent phase change is expected for this
> QRC/LO setup, or what should be reset/held to preserve a readout boundary?
> We plan to keep calibration, verification, and the circuit that uses the
> boundary inside one Cluster session, with a fresh check after any reset.
