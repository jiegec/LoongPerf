---
hide:
  - navigation
---
# Throughput of the variable-latency units

The divider and the transcendental units accept a new operation before the
previous one finishes, but the *initiation interval* depends on the operands, so a
throughput number is only meaningful together with the operands it was measured
with. Three classes appear everywhere, and each is a separate experiment:

| instruction | zero operand | short quotient | subnormal operand or widest quotient |
| --- | --- | --- | --- |
| `div.w`, `mod.w` | — | 3.5 | 12 |
| `div.wu`, `mod.wu` | — | 3.5 | 12.5 |
| `div.d`, `mod.d` | — | 3.5 | 20 |
| `div.du`, `mod.du` | — | 3.5 | 20.5 |
| `vdiv.b` / `vmod.b` | 13.5 | 25.5 / 29.5 | 29.5 / 33.5 |
| `vdiv.bu` / `vmod.bu` | 13.5 | 25.5 / 29.5 | 33.5 / 37.5 |
| `vdiv.h` / `vmod.h` | 7.5 | 13.5 / 15.5 | 19.5 / 21.5 |
| `vdiv.hu` / `vmod.hu` | 7.5 | 13.5 / 15.5 | 21.5 / 23.5 |
| `vdiv.w` / `vmod.w` | 4.5 | 7.5 / 8.5 | 14.5 / 15.5 |
| `vdiv.wu` / `vmod.wu` | 4.5 | 7.5 / 8.5 | 15.5 / 16.5 |
| `vdiv.d` / `vmod.d` | 3 | 4.5 / 5 | 12 / 12.5 |
| `vdiv.du` / `vmod.du` | 3 | 4.5 / 5 | 12.5 / 13 |
| `fdiv.s`, `frecip.s` | 1.5 | 2 | 3.75 |
| `fdiv.d`, `frecip.d` | 1.5 | 2 | 5.5 |
| `fsqrt.s` | 1.5 | 2 | 5.25 |
| `fsqrt.d` | 1.5 | 2 | 8.75 |
| `frsqrt.s` | 2.25 | 3.25 | 8 |
| `frsqrt.d` | 2.25 | 3.25 | 13.25 |
| `vfdiv.s`, `vfrecip.s` | 4.5 | 6.5 | 13.5 |
| `vfdiv.d`, `vfrecip.d` | 3 | 4 | 11 |
| `vfsqrt.s` | 4.5 | 6.5 | 19.5 |
| `vfsqrt.d` | 3 | 4 | 17.5 |
| `vfrsqrt.s` | 7.5 | 11.5 | 30.5 |
| `vfrsqrt.d` | 4.5 | 6.5 | 26.5 |

The zero-operand class exists only for the vector integer divides of an exact
quotient and for the floating-point units: a zero dividend short-circuits the
divider, and the transcendental units short-circuit on a zero input. The short
class is `1/1`, `1.0/1.0`, `sqrt(1)` and `rsqrt(1)`, which use the short/exact path. The slow class is the longest latency class: a subnormal operand
(`1.0/maxsub`, `sqrt(maxsub)`, `rsqrt(maxsub)`), and for the integer remainders an
unsigned maximum divided by 1, which needs the widest possible quotient. The
scalar integer dividers have no zero-operand shortcut, so they only record two.

The eight-lane bodies measure the initiation interval, not the latency, because
the lanes are independent and the unit is pipelined. That holds as long as the
lane count is at least the interval, which it is here: the tightest ratio is
`vdiv.d` at 26/12 and `fdiv.s` at 16/3.75.

LA464 measures the same classes with a longer initiation interval. Its scalar
floating-point divider needs 4.5, 5.5 and 9 cycles per instruction for `fdiv.s` and
4.5, 5.5 and 12.5 for `fdiv.d`, against 1.5, 2 and 3.75 or 5.5 on LA664, so the
scalar unit is about three times slower there even though the latency classes are
identical. The vector forms are much closer (`vfdiv.d` 4.5/5.5/12.5 against
3/4/11), because LA464 divides several lanes per pass instead of widening the
scalar datapath. The integer dividers are the same on both cores: 3.5 for the short
class and 12 to 20.5 for the widest quotient.

A taken branch is the opposite case: its spread comes from the branch target
buffer, not from the operands, so it stays one experiment with a
`cpi_min`/`cpi_max` range of 1 to 3 cycles instead of several experiments.

