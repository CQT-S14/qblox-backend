# Paul Qblox readout investigation — 14 December 2026

Branch: `eo-2qgates-paul-calibration`. Source: Paul's shared `sinq9` at
`qiboteam/qibolab_platforms_nqch`, `qblox-demo` commit
`5216d5693a7495b53d6b81c32d59921ed9230aa2`. The shared `platform.py`,
`parameters.json`, and `calibration.json` matched our pinned copies byte for
byte. Hardware jobs ran on `nqch-login` under the
`elis_qblox_readout_debug` reservation. No CZ pulse ran. The q2 fast-reset
notebook circuit was replayed from a guarded server script.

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

The remaining failure was a full Cluster reset that can rotate the no-X
readout signal between acquisitions. This happens even when no X pulse is
requested and no user-readable setting changes. It also appeared between
separate QiboLab runs using Paul's installed environment. The exact internal
phase mechanism is not identified; the observed trigger is repeated full
reset. The old readout procedure reset before every reference,
verification, and circuit. It could therefore fit a good line, then apply it to
an IQ cloud that had moved. The safety check correctly stopped that run.

The Paul branch now resets once at the start of a reserved session, then
reprograms later batches without another full reset. Calibration, independent
verification, and the circuit that uses the boundary share this session.
Production readout fitting and verification passed on q2, q3, q4, and q9.
The exact internal source of the reset-induced phase change remains unknown.

![No-X-only reset control](figures/paul_readout_reset_control.png)

![Before and after calibration reconciliation](figures/paul_readout_fix_controls.png)

![The q3 SSRO fit and failed verification](figures/paul_readout_ssro_reset_failure.png)

![The q3 SSRO fit and successful same-session verification](figures/paul_session_ssro_q3.png)

The first figure shows four separate **no-X** acquisitions per panel. Reducing
resets held the IQ position stable; repeating full resets sometimes moved it.
The second figure compares zero, one, and two requested X pulses with and
without the two configuration corrections. The third shows the actual q3
classification line: it separates the first no-X and X clouds, but the next
no-X cloud moves across that same line after a reset.
The fourth shows the same test after holding one Cluster session: the fitted
boundary still separates the new verification shots.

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
| Same-session fit and verification, diagnostic runner | `72023` q3, `72025` q4, `72026` q2 | All passed independent 1,000-shot verification. Ground/X fractions were q3 99.5%/91.1%, q4 99.7%/95.0%, q2 97.1%/93.4%. |
| Same-session fit and verification, production Paul runner | `72027` q3, `72028` q4, `72029` q2, `72031` q9 | All passed: ground/X fractions q3 99.4%/92.5%, q4 99.5%/93.2%, q2 97.5%/93.4%, q9 99.1%/92.2%. These fractions include state preparation errors. |
| Exact two-round fast-reset notebook circuit on q2 | `72030` | After fresh same-session calibration, 1,000 shots ran; 964 ended in `0` and 36 in `1`. No CZ was used. |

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
`tests/test_paul_offline.py`. The production Paul workflow now offers
`paul_readout_session(backend)` to keep calibration and circuit execution in
one configuration epoch. The original fast-reset/Carlo branch remains a
separate workflow.

## What remains before QEC hardware runs

The q2 fast-reset path is now demonstrated. The q3, q4, and q9 readout checks
passed individually. The remaining multi-qubit test is whether each
classifier stays valid when switching among q3, q4, and q9 inside one session,
and when the final circuit uses a different set of sequencers. Then screen the
q3–q4/q4–q9 CZs before running eligible conditional-operation notebooks.
The five-qubit repetition code still lacks the required connected CZ graph.

The later CZ timing fix, full pair screen, and eligible notebook replay results
are in the [CZ and conditional-circuit report](paul-cz-latency-and-conditional-validation-2026-12-14.md).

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
> reset before each reference and verification. On q3, a fit separated the
> first references by 5.41 sigma, but the next reset moved the no-X cloud and
> verification classified every no-X shot incorrectly. See the reset-control
> and SSRO-failure plots. We subsequently kept the entire calibration and
> circuit in one Cluster session. Fresh q2, q3, q4, and q9 readout checks now
> pass, and the q2 two-round fast-reset circuit completed 1,000 shots with
> 96.4% final zero outcomes. We have not yet screened CZ pairs.
>
> Do you know whether this reset-dependent phase change is expected for this
> QRC/LO setup, or what should be reset/held to preserve a readout boundary?
> Our current workaround is to keep calibration, verification, and the circuit
> inside one session, and recalibrate after any full reset.
