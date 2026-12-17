---
hide:
  - navigation
---
# Summary

| instruction | range (cycles) | long-path cost |
| --- | --- | --- |
| `div.w`/`mod.w` | 5-22 | 7 + 2 quotient bits per cycle |
| `div.wu`/`mod.wu` | 5-23 | same |
| `div.d`/`mod.d` | 5-38 | same |
| `div.du`/`mod.du` | 5-39 | same |
| `vdiv.b`/`vmod.b` | 29-61 / 29-69 | 16 cycles of digit work, one digit = 8 cycles |
| `vdiv.bu`/`vmod.bu` | 29-69 / 29-77 | same |
| `vdiv.h`/`vmod.h` | 17-41 / 17-45 | one digit = 4 cycles |
| `vdiv.hu`/`vmod.hu` | 17-45 / 17-49 | same |
| `vdiv.w`/`vmod.w` | 11-31 / 11-33 | one digit = 2 cycles |
| `vdiv.wu`/`vmod.wu` | 11-33 / 11-35 | same |
| `vdiv.d`/`vmod.d` | 8-26 / 8-27 | one digit = 1 cycle |
| `vdiv.du`/`vmod.du` | 8-27 / 8-28 | same |
| `fdiv.s` | 8-17 | 10 + 1 digit time (6) |
| `fdiv.d` | 8-24 | 10 + 1 digit time (13) |
| `vfdiv.s` | 11-29 | 15 + 2 digit times |
| `vfdiv.d` | 8-24 | identical to `fdiv.d` |
| `fsqrt.s` | 8-23 | 10 + 2 digit times |
| `fsqrt.d` | 8-37 | same |
| `vfsqrt.s` | 11-41 | 15 + 4 digit times |
| `vfsqrt.d` | 8-37 | identical to `fsqrt.d` |
| `frsqrt.s` | 11-34 | 15 + 3 digit times |
| `frsqrt.d` | 11-55 | same |
| `vfrsqrt.s` | 17-63 | 25 + 6 digit times |
| `vfrsqrt.d` | 11-55 | identical to `frsqrt.d` |
| `frecip.s` | 8-17 | 10 + 1 digit time |
| `frecip.d` | 8-24 | same |
| `vfrecip.s` | 11-29 | 15 + 2 digit times |
| `vfrecip.d` | 8-24 | identical to `frecip.d` |

Every entry in this table holds for both cores except `mod.wu` (5-22 on LA464,
5-23 on LA664) and `mod.du` (5-38 against 5-39), the only two numbers that the
two microarchitectures do not share.

Load latency is a fixed number per class, with the single LA664 forwarding case:

| load | LA664 | LA464 |
| --- | --- | --- |
| integer load, any form or operand | 4 | 4 |
| `ld.d`, `ldptr.d` whose result feeds the next base address | 3 | 4 |
| `fld.*`, `fldx.*`, `fldgt.*`, `fldle.*` | 5 | 5 |
| `vld`, `xvld`, `vldx`, `xvldx`, `vldrepl.*` | 5 | 5 |

The floating-point cases are sample points, not an exhaustive set of classes:
`fdiv` and `fsqrt` form terminating digit ladders, `frsqrt` has near-square and
one-ulp-above-power-of-two intermediates, and `frecip` has only the power-of-two
exact point and the full inexact path.  The integer ladders are continuous in
the quotient: their `cases` entries are named special cases (zero dividend,
one-digit quotient, full-width quotient), and the notes carry the formula for
everything in between.  In both families every case carries the operand setup
and the `bench` command that provokes it, so any number on a page can be
reproduced by copy and paste.  Cases that need a helper instruction also record
its calibrated cost as `chain_latency`.

