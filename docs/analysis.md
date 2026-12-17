---
hide:
  - navigation
---
# Analysis

What the measurements say about the LA664 and LA464 cores: the latency models
behind the instructions whose timing depends on their operands. How those
numbers are produced is on the [Methodology](methodology.md) page.

The two cores share most of these models. Where they differ, the difference
is called out next to the numbers: the floating-point units and the vector
integer divider match on every recorded class, the scalar integer divider
differs only in how the remainder path terminates, and LA464 has no XOR zeroing
idiom (see below).

## Integer division and remainder

Every integer divide and remainder instruction has a data-dependent latency, and
the data records the measured minimum and maximum instead of a single number.
Both extremes follow from a model that needs only the width of the element and
the number of significant quotient bits, so the ranges were derived from the
model rather than found by brute-force search.

Two properties of the divider explain most of the surprising numbers:

* it divides magnitudes, so the sign of the dividend and divisor never changes
  the timing, only the width of the quotient magnitude;
* it skips trailing zero digits, so a dividend with many low zero bits is much
  cheaper than its bit count suggests.

Both are visible in the data. `div.d` peaks at 38 cycles for
`0x7fffffffffffffff / 1` (a 63-bit quotient) rather than 39, because a signed
quotient magnitude of 64 bits always has its low 63 bits clear and is therefore
cheap, and `-2^63 / 1` measures 8 cycles because 62 of its trailing zeros are
skipped.

### Scalar divider

The scalar divider retires two quotient bits per cycle:

```text
latency = 7 + floor(quotient_bits / 2)
```

so `div.w` tops out at 22 cycles (23 for `div.wu` with a full 32-bit quotient)
and `div.d` at 38 (39 for `div.du`). The minimum is 5 with a zero dividend and a
divisor of 2 or more; a divisor of 1 costs one extra cycle because the quotient
equals the dividend and is therefore never zero.

```text
div.d, dividend = 2^n - 1, divisor = 1
  n=1   7    n=9  11    n=17 15    n=33 23    n=49 31
  n=4   9    n=13 13    n=25 19    n=41 27    n=57 35
  n=8  11    n=15 14    n=31 22    n=48 31    n=63 38
```

Powers of two are much faster than their bit count suggests, because the
quotient is narrow: `0x10 / 1` takes 7 cycles while `0xf / 1` takes 9, and a
dividend with an even number of trailing zeros collapses further, since the
divider normalises two bits per step.

`mod` and `div` are the same instruction unit. On LA664 they measure identically
for every width (5-22, 5-23, 5-38 and 5-39), but on LA464 the remainder path
leaves the long path as soon as the remainder becomes zero, which costs the last
digit:

```text
                 div.w   div.wu   div.d   div.du
LA664            5-22     5-23    5-38     5-39
LA464            5-22     5-23    5-38     5-39
LA664 mod.*      5-22     5-23    5-38     5-39
LA464 mod.*      5-22     5-22    5-38     5-38
```

A wide quotient with a zero remainder only exists for divisor 1 (`max / 1` and
`-1 / 1`), so the divide reaches 23 and 39 through that case while the remainder
never does on LA464. Both cores agree on `mod.w` and `mod.d`, where a 31-bit or
63-bit quotient is wide enough with a non-zero remainder.

The resulting cycle model is:

```text
bit_length(q) = number of significant bits in the magnitude q
ctz(q)        = number of trailing zero bits in q

scalar_divmod_cycles(a, b, op, arch):        # b != 0
    q = trunc(|a| / |b|)
    r = |a| - q * |b|
    if q == 0:
        return 6 if |b| == 1 else 5
    # the unit retires two quotient bits per cycle and skips trailing
    # zero pairs of the quotient magnitude
    q_bits = bit_length(q) - 2 * floor(ctz(q) / 2)
    if op == "mod" and arch == LA464 and r == 0:
        q_bits = max(0, q_bits - 1)          # remainder exits before last digit
    return 7 + floor(q_bits / 2)
```

### Vector divider

The vector divider is much wider per quotient bit but has a larger fixed cost,
which is why its range is *narrower* than the scalar one even though the vector
instruction divides several times as many bits:

```text
step = 64 / width
active = min(number of lanes with nonzero quotient, step)
span = max(bit_length(|quotient|) - ctz(|quotient|)) over nonzero lanes

latency = 5 + step * 3                                  if all quotients are zero
latency = 5 + step * 3 + active * (3 + floor(span / 4)) otherwise
```

where `width` is the element width in bits and `active` is capped at `step =
64/width` (the cost stops growing once 64 bits of dividend are active).  With
all `step` lanes active this reduces to the all-lane form
`5 + (64/width) * (6 + floor(quotient_bits/4))`, where `quotient_bits` is the
span from the highest to the lowest set bit of the quotient magnitude
(trailing zero bits cost nothing).  This reduces to

| elements | multiplier of `floor(bits/4)` | minimum | maximum (signed / unsigned) |
| --- | --- | --- | --- |
| `.d` (64-bit) | 11 + 1 × | 8 | 26 / 27 |
| `.w` (32-bit) | 17 + 2 × | 11 | 31 / 33 |
| `.h` (16-bit) | 29 + 4 × | 17 | 41 / 45 |
| `.b` (8-bit) | 53 + 8 × | 29 | 61 / 69 |

The minimum is always the zero-dividend case and does not depend on the divisor.
A full-width quotient always costs 16 cycles of refinement on top of the base,
whatever the element width, so an 8-bit vector divide is almost three times
slower than a 64-bit one: `xvdiv.bu` takes 69 cycles against 39 for `div.du`.

Two more properties show up in the measurements:

* the lanes are processed in parallel. LSX and LASX are identical for every
  element width although LASX carries twice as many lanes, and the low and high
  128-bit halves are not serialised either:

  ```text
  quotient        LSX vdiv      LASX xvdiv
  0x7fffffffffffffff  25.93        25.99     (.d)
  0x7fffffff          30.99        30.98     (.w)
  0x7fff              40.99        40.93     (.h)
  0x7f                60.97        60.97     (.b)
  ```

* only the element width sets the per-bit rate: the divider behaves like one
  256-bit datapath that retires 16 quotient bits per cycle in aggregate, 4 bits
  per lane for `.d`, 2 for `.w`, 1 for `.h` and one bit every other cycle for
  `.b`.

Like the scalar divider, the vector unit divides magnitudes only and skips
trailing zero digits: `2^40 / 1` (a 41-bit quotient) still measures 11 cycles
because the 40 trailing zeros cost nothing.

LA464 and LA664 agree on every vector integer number: 29-61 for `.b`, 17-41 for
`.h`, 11-31 for `.w` and 8-26 for `.d`, with `mod` one digit behind (29-69,
17-45, 11-33 and 8-27), and both cores give LSX and LASX the same range.

`mod` costs one extra digit, because the remainder needs the last digit that the
quotient path can discard, which adds 1, 2, 4 or 8 cycles depending on the
element width: 27/33/45/69 signed and 28/35/49/77 unsigned.

The cycle model including idle lanes is:

```text
vector_divmod_cycles(dividends, divisors, width, op):
    # quotient and remainder are taken lane-wise; width is 64, 32, 16 or 8
    quotients = [trunc(|a| / |b|) for each lane]
    step = 64 // width                      # lanes in one 64-bit saturation group
    active = min(count(q != 0 for q in quotients), step)
    if active == 0:
        L = 5 + step * 3
    else:
        # trailing zero bits of each quotient do not cost digits; only the
        # span from the highest to the lowest set bit matters
        span = max(bit_length(q) - ctz(q) for q in quotients if q != 0)
        n = floor(span / 4)
        L = 5 + step * 3 + active * (3 + n)
    if op == "mod":
        L += step * (1 if active else 0)     # one extra digit for the remainder
    return L
```

Idle lanes are therefore explicit in the model: each active lane contributes
one `(3 + n)` term, up to the `step = 64/width` saturation point.  The `Idle
lanes` table gives the measured values for maximum-width quotients; for
`vdiv.du` both one and two active lanes saturate at 27 cycles.

### Idle lanes

A vector divide only pays for the lanes that need work. With divisor 1, which is
a fixed point for the measured value, and a number of active lanes:

```text
             1 lane   2 lanes  4 lanes  8 lanes  16 lanes
vdiv.bu        34       39       49       69        69
vdiv.hu        24       31       45       45        —
vdiv.wu        22       33       33       —         —
vdiv.du        27       27       —        —         —
```

The saving saturates once 64 bits of dividend are active, and the extra lanes
beyond that are free. A vector whose bytes are only partly non-zero therefore
measures well below the maximum recorded in the data, which assumes every lane
is active.

## Floating-point division, square root and reciprocal

The floating-point divide, square root, reciprocal-square-root and reciprocal
units (and their scalar, LSX and LASX forms) all have operand-dependent
latency. They share the same digit-time maximum: a result is produced one
four-bit "digit" of the mantissa at a time, and the maximum cost is:

```text
D = ceil(mantissa / 4)          maximum digits: D = 13 double (52 bits), 6 single (23 bits)

fdiv, frecip    up to base + 1*D
fsqrt           up to base + 2*D
frsqrt          up to base + 3*D
```

Early termination is not identical across the four operations. `fdiv` and
`fsqrt` stop when a terminating result's remainder reaches zero, so their
latency is a staircase over the number of mantissa digits actually needed;
`frsqrt` also shows intermediate latencies on some inexact near-square inputs;
`frecip` has only the exact power-of-two point and the full inexact class. The
cases recorded in the JSON are sample points (endpoints and special paths), not
an exhaustive partition of the inputs. The approximate `frecipe` and `frsqrte`
instructions are fixed 5-cycle operations and do not follow this variable-latency
model.

"Exact" means the mathematical result is exactly representable in the format:
for example `1.0/2.0`, `1.5/1.0`, `3.0/4.0`, or `sqrt(2.25) = 1.5`.  The
recorded exact samples mostly use powers of two, but `sqrt` can terminate early
for any exact binary square, which is what produces the intermediate ladder
described below.  Three further effects shift the numbers:

* an input of `0`, `Inf` or `NaN` short-circuits the unit;
* a quotient or root that overflows to `Inf` or underflows to zero is detected
  early and is *cheaper* than a normal inexact result;
* a subnormal operand costs one extra digit time, while a tiny inexact *result*
  rather than a tiny operand saves one cycle instead.

Each class has a reproducible recipe, and the JSON stores it with the class (the
`cases` array carries the `init`, the `asm` and the full `bench` command):

| class | recipe |
| --- | --- |
| `0`, `Inf`, `NaN` input | dividend or input `0`, divisor `1.0`; a fixed point |
| overflow or underflow | dividend `max`, divisor `minnorm`; needs the reset helper, because the quotient is `Inf` and a chain would then measure the `Inf` input class |
| exact | `1.0/1.0`, `sqrt(1.0)`, `rsqrt(1.0)`, `1/1.0`; all fixed points |
| exact, subnormal operand | `maxsub/maxsub`, `sqrt(2^-1024)`, `1/2^-1023`: a subnormal whose result is exact |
| inexact | divisor chain started at `3.0`, `sqrt(2.0)`, `rsqrt(2.0)`, `1/3.0`; needs the helper except for the divisor chain |
| inexact, subnormal operand | `1.0/maxsub` (division) or `sqrt(maxsub)`, `rsqrt(maxsub)`, `1/maxsub` |
| tiny inexact result (single precision) | `1.0/max` |
| one ulp above an exact power of two (`rsqrt`) | `1+2^-52` (double) or `1+2^-23` (single) |

The pseudocode in each subsection returns the LA664 latency in cycles for a
finite scalar input. All four units use these helpers:

```text
M = 52 for double, 23 for single
D = ceil(M / 4)                      # 13 double, 6 single

last_frac_bit(z)                     # least-significant 1 of normalized fraction; 0 for power of two
is_subnormal(x)                      # exponent field is zero, fraction != 0
is_special(x)                        # 0, Inf, NaN (and invalid input for sqrt/rsqrt)
is_exact_representable(z)            # z is exactly a finite value of this format
is_next_above_power_of_two(x)        # normalized fraction is one ulp: 1 + 2^-M
result_overflows_or_underflows(z)

vector_latency(L, precision):
    if precision == single: return 2*L - 5
    return L                         # vector double matches scalar double
```

LSX and LASX behave the same; the number of vector lanes does not change the
latency.  The pseudocode covers the measured classes and ladders and does not
attempt arbitrary combinations such as a subnormal operand together with an
overflow.

### Division

#### Scalar

```text
                0/Inf/NaN  ovf/unf  exact  exact+subnormal  inexact  inexact+subnormal
fdiv.s              8        9       10          11           16          17
fdiv.d              8        9       10          11           23          24
```

The long path is `10 + ceil(52/4) = 23` for double and `10 + ceil(23/4) = 16`
for single, which means four quotient bits per cycle. `1.0/max` (a tiny inexact
result) measures 15 rather than 16 in single precision, and `minnorm/3` behaves
the same way.

#### Vector

`vfdiv.d` and `xvfdiv.d` reproduce the scalar numbers exactly, lane count
included, because the vector unit matches the scalar divider for 64-bit
elements. Single precision runs at half rate:

```text
                        0/Inf/NaN  ovf/unf  exact  exact+subnormal  inexact  inexact+subnormal
vfdiv.s, xvfdiv.s           11      13      15          17           27          29
```

so the vector single-precision divide is *slower* than the scalar one (27
against 16) while both doubles are identical. Every class obeys
`latency(single-precision vector) = 2*latency(single-precision scalar) - 5`, and
the five saved cycles are the setup and rounding steps that the two datapath
passes share.

For a terminating quotient `1 + 2^-k` (constructed as `(1+2^-k)/1.0`, and
cross-checked with a fixed chain alternating `/2.0` and `/0.5`), `fdiv.d` gives
10, 10, 11, 11, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23 cycles
for k = 1, 2, 3, 4, 6, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52. This is
`10 + ceil((k-2)/4)` for k >= 1: one cycle per extra 4-bit quotient digit.
`fdiv.s` shows the same staircase over 10-16 cycles. The vector double forms
reproduce scalar `fdiv.d`; the vector single forms reproduce `2*scalar - 5`
over the same staircase (15-27 cycles). The exact and inexact cases in the
JSON are the endpoints of this ladder, not its only possible values.

The cycle model for the measured ladder is:

```text
fdiv_cycles(x, y, precision):
    if is_special(x) or is_special(y):
        return 8
    if result_overflows_or_underflows(x / y):
        return 9
    if is_exact_representable(x / y):
        k = last_frac_bit(x / y)
        digits = max(0, ceil((k - 2) / 4))
    else:
        digits = D
    L = 10 + digits
    if precision == single and not is_exact_representable(x / y)
       and is_subnormal(x / y):
        L -= 1                                  # tiny inexact result class
    if is_subnormal(x) or is_subnormal(y):
        L += 1
    return L
```

### Square root

`fsqrt` costs two digit times, so the long path is `10 + 2*13 = 36` for double
and `10 + 2*6 = 22` for single. There is no overflow class because a square root
cannot overflow.  The recorded exact sample is a power of two (`sqrt(1.0)`),
but any exact binary square, such as `(1+2^-k)^2`, terminates early and gives
the intermediate ladder below.

#### Scalar

```text
                0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
fsqrt.s             8       10          11           22          23
fsqrt.d             8       10          11           36          37
```

`sqrt(minnorm)` is exact and measures 10, while `sqrt(maxsub)` measures 37
because the input is subnormal.

#### Vector

```text
                        0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
vfsqrt.d, xvfsqrt.d         8       10          11           36          37
vfsqrt.s, xvfsqrt.s        11       15          17           39          41
```

The 64-bit lanes reproduce the scalar numbers; single precision makes the two
datapath passes that the divider also makes for division, giving
`2*22 - 5 = 39`.

The exact-root class also forms a ladder. For an input `(1+2^-k)^2`, whose
square root is the terminating value `1+2^-k`, `fsqrt.d` measured 10-23 cycles
for k = 1..26 (with the inexact maximum 36), while `fsqrt.s` measured 10-15
cycles for k = 1..11 (inexact maximum 22). The vector double forms match the
scalar values; the vector single forms match `2*scalar - 5` (15-25 cycles for
those exact roots, 39 maximum inexact).

The cycle model for the exact-root ladder is:

```text
fsqrt_cycles(x, precision):
    if is_special(x):
        return 8
    if is_exact_representable(sqrt(x)):
        k = last_frac_bit(sqrt(x))
        digits = max(0, ceil((k - 1) / 2))
    else:
        digits = 2 * D
    L = 10 + digits
    if is_subnormal(x):
        L += 1
    return L
```

### Reciprocal square root

`frsqrt` costs three digit times, so the long path is `15 + 3*13 = 54` and
`15 + 3*6 = 33`. Exact results occur for powers of four (a power of two with
even exponent), and the recorded exact sample is `rsqrt(1.0)`. It also has an
extra intermediate class for inputs one ulp above an exact power of two
(`1 + 2^-52` for double, `1 + 2^-23` for single); larger increments are
inexact and take the full path.

#### Scalar

```text
                0/Inf/NaN  exact  exact+subnormal  one ulp above  inexact  inexact+subnormal
frsqrt.s            11      15          16               27            33          34
frsqrt.d            11      15          16               41            54          55
```

#### Vector

```text
                        0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
vfrsqrt.d, xvfrsqrt.d       11      15          16           54          55
vfrsqrt.s, xvfrsqrt.s       17      25          27           61          63
vfrsqrt.s intermediate class (one ulp above an exact power of two): 49
```

The single-precision vector form measures `2*33 - 5 = 61` for the general case,
the same rule as the other units.

`frsqrt` is not a simple terminating-digit ladder. On an input `(1+2^-k)^2`,
where `sqrt(x)` is `1+2^-k` but `1/sqrt(x)` is inexact, `frsqrt.d` still
measured intermediate latencies of 28-41 cycles for k = 1..26 and `frsqrt.s`
21-26 cycles for k = 1..11; the one-ulp-above-power-of-two case is 41/27 cycles
for double/single. The vector double forms match the scalar values; the vector
single forms match `2*scalar - 5` (for example 37-47 cycles on those near-square
inputs, 49 for the one-ulp-above-power-of-two case, and 61 maximum inexact). This
is a separate behavior from the simple terminating quotient/root ladders of
`fdiv` and `fsqrt`.

The cycle model for the two intermediate branches is:

```text
frsqrt_cycles(x, precision):
    if is_special(x):
        return 11
    if is_exact_representable(1 / sqrt(x)):
        L = 15                                  # exact power-of-two result
    elif is_exact_representable(sqrt(x)):
        # sqrt(x) terminates but 1/sqrt(x) is still inexact: near-square ladder
        m = last_frac_bit(sqrt(x))
        L = 15 + D + max(0, ceil((m - 1) / 2))
    elif is_next_above_power_of_two(x):
        L = 15 + 2 * D                          # one ulp above a power of two
    else:
        L = 15 + 3 * D                          # full inexact path
    if is_subnormal(x):
        L += 1
    return L
```

### Reciprocal

`frecip` has a single operand and the same digit time as division, so it repeats
the division numbers apart from the paths that involve the second operand.

#### Scalar

```text
                0/Inf/NaN  exact  exact+subnormal  tiny inexact  inexact  inexact+subnormal
frecip.s            8       10          11             15          16          17
frecip.d            8       10          11             —           23          24
```

An exact reciprocal requires a power of two; the subnormal case is `1/maxsub`,
which measures 24 in double precision.

#### Vector

```text
                        0/Inf/NaN  exact  exact+subnormal  tiny inexact  inexact  inexact+subnormal
vfrecip.d, xvfrecip.d       8       10          11             —           23          24
vfrecip.s, xvfrecip.s      11       15          17             25          27          29
```

No intermediate digit ladder was observed for `frecip`: a finite binary
reciprocal requires a power-of-two input (exact 10 cycles for both scalar
precisions, 15 for vector single), and all other tested inputs take the full
inexact path (23/16 cycles for scalar double/single, 23/27 for vector
double/single). The tiny-inexact single-precision case (15) is a separate
early-result path, not a partial digit ladder.


Its cycle model has no intermediate ladder branch:

```text
frecip_cycles(x, precision):
    if is_special(x):
        return 8
    if is_exact_representable(1 / x):           # finite reciprocal => power of two
        L = 10
    else:
        L = 10 + D                              # full inexact path
        if precision == single and is_subnormal(1 / x):
            L -= 1                              # tiny inexact result class
    if is_subnormal(x):
        L += 1
    return L
```

## Load latency

Loads have a fixed latency, with a single exception.

| load | LA664 | LA464 |
| --- | --- | --- |
| `ld.*`, `ldptr.*`, `ldx.*`, `ldgt.*`, `ldle.*` | 4 | 4 |
| `fld.*`, `fldx.*`, `fldgt.*`, `fldle.*` | 5 | 5 |
| `vld`, `xvld`, `vldx`, `xvldx`, `vldrepl.*` | 5 | 5 |

The exception is LA664's 64-bit integer load: when the loaded value becomes the
base address of the next load, it forwards in 3 cycles instead of 4. Nothing else
is faster or slower. The width does not matter, the index and bound operands read
exactly like the base operand, and an ALU operation in the chain simply adds its
own latency:

```text
ld.d $r4, $r4, 0                    3.04   the 3-cycle forwarding case
ld.d $r4, $r4, 0; add.d $r4, $r4, $r5    5.04   4 + add.d
add.d $r4, $r4, $r5; ld.d $r4, $r4, 0    5.06   add.d + 4
ldx.d $r4, $r20, $r4                4.00   index operand, no extra cycle
```

The same holds on LA464, whose `ld.d` pointer chase measures 3.98 cycles: 4
everywhere, and only LA664 adds the 3-cycle base-address case. The floating-point
loads are one cycle slower because their chains have to bring the value back
through `movfr2gr` (2 cycles): `fld.d $f0, $r4, 0; movfr2gr.d $r4, $f0` measures
6.98, which is the 5-cycle load plus the move. The vector loads are 5 as well and
are measured with a pick-based chase,
`vld $vr0, $r20, 0; vpickve2gr.d $r4, $vr0, 0; add.d $r20, $r20, $r4` (9 cycles for
LSX, 11 for LASX, minus the 3- or 5-cycle pick and one cycle of `add.d`).

Every load number in the data is the load latency itself. Where a chain contains
an extra operation, the recorded `chain_latency` subtracts it, so a page never
shows a chain cost as if it were the load.

### What does not change the latency

All of these numbers are L1D hits with a hot, 64-byte-aligned buffer. A vector
access that crosses a cache line is counted as two operations by the load counter
`0xa8` (see the [Methodology](methodology.md) page), but the latency data was
taken with aligned buffers, so unaligned latency is unmeasured rather than
measured-and-equal.

## Throughput of the variable-latency units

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

## Zeroing idioms

LA664 recognizes the XOR zeroing idiom at rename time.  For `xor`, `vxor.v`
and `xvxor.v`, when the two sources are the same register the result is known
to be zero: the source dependency is removed and the operation does not occupy
the normal integer/vector ALU path.  The destination does not have to match the
sources, so `xor rd, rj, rj`, `vxor.v vd, vj, vj` and
`xvxor.v xd, xj, xj` all qualify as long as the two sources are equal.

| instruction | condition | 8 operations, cycles | effective rate |
| --- | --- | ---: | ---: |
| `xor` | `rj == rk` | 1.33 | ~6/cycle |
| `vxor.v` | `vj == vk` | 1.33 | ~6/cycle |
| `xvxor.v` | `xj == xk` | 1.33 | ~6/cycle |

The important consequence is that the zeroing form can be used to break a
dependency chain, but only when the two source registers are equal.  Writing
the destination equal to a source is not the condition: a real dependency such
as `vxor.v vd, vj, vd` still takes the full 8-cycle dependent-chain time.

Subtraction does not have this behaviour.  `sub.d $r4, $r4, $r4` takes 8
cycles for 8 dependent operations, while `sub.d $r4, $r5, $r5` runs at the
ordinary 2-cycle throughput.  The same is true for `sub.w`, `vsub.*` and
`xvsub.*`.  Other zero-producing two-source operations were also checked and
do not trigger the zeroing path:

| instruction family | same sources, independent dest | independent sources |
| --- | ---: | ---: |
| `andn`, `slt`, `sltu` | 2.00 | 2.00 |
| `vandn.v`, `vslt.*`, `xvandn.v`, `xvslt.*` | 2.00 | 2.00 |
| `vabsd.*`, `xvabsd.*` | 4.00 | 4.00 |
| `sub.*`, `vsub.*`, `xvsub.*` | 2.00 | 2.00 |
| `x86xor.w` (flags only, no GPR result) | 16.00 | 16.00 |

So the zeroing idiom is specific to the XOR family and only fires when the two
source registers are equal.  It is not a property of every operation whose two
sources happen to produce zero.

LA464 has no zeroing idiom.

Related rename-time optimisations were checked as well.  LA664 does not appear
to eliminate register moves.  A dependent chain of
`move $r4, $r4` (assembled as the usual OR-with-zero form) still takes 8
cycles for 8 instructions; a non-dependent sequence such as `move $r4, $r5`
runs at the ordinary 2-cycle throughput instead of a faster rename-only path.
The same holds for the explicit `or $r4, $r4, $r0` and `or $r4, $r5, $r0`
forms, so there is no visible move elimination on this core.

| sequence | 8 operations, cycles |
| --- | ---: |
| `move $r4, $r4` (dependent) | 8.00 |
| `move $r4, $r5` | 2.00 |
| `or $r4, $r4, $r0` (dependent) | 8.00 |
| `or $r4, $r5, $r0` | 2.00 |
| `vand.v $vr0, $vr1, $vr1` | 2.00 |
| `vor.v $vr0, $vr1, $vr1` | 2.00 |
| `vori.b $vr0, $vr1, 0` | 2.00 |

There is also no ones idiom.  `nor` and `orn` with equal sources produce all
ones, but they still run at the ordinary 2-cycle throughput, and the
dependent `nor $r4, $r4, $r4` form takes the full 8 cycles.  The vector forms
`vnor.v` and `vorn.v` behave the same way.  A vector compare with equal sources
(`vseq.*` / `xvseq.*`) also produces all ones but is not treated as a
rename-time ones idiom: the same-source form is 2.00 cycles and the dependent
all-same form is 8.00 cycles.

| sequence | 8 operations, cycles |
| --- | ---: |
| `nor $r4, $r5, $r5` | 2.00 |
| `nor $r4, $r4, $r4` (dependent) | 8.00 |
| `orn $r4, $r5, $r5` | 2.00 |
| `vnor.v $vr0, $vr1, $vr1` | 2.00 |
| `vorn.v $vr0, $vr1, $vr1` | 2.00 |
| `vseq.b $vr0, $vr1, $vr1` | 2.00 |
| `vseq.b $vr0, $vr0, $vr0` (dependent) | 8.00 |
| `xvseq.b $xr0, $xr1, $xr1` | 2.00 |

So on LA664 the only rename-level constant idiom found so far is the XOR
zeroing idiom described above.  Move elimination and a ones idiom were not
observed.

## Summary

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

## LA664 versus LA464

Only the differences are listed. `A -> B` means LA464 -> LA664; throughput is
in instructions per cycle (higher is faster) and latency in cycles (lower is
faster).

### Base

Floating point: `fadd.*` and `fsub.*` fall from 5 to 3 cycles; the 54 scalar
FP ALU and conversion instructions (add/sub included) double from 2 to 4 IPC:
add/sub, min/max, abs/neg, `fclass`, `fcopysign`, `fmov`, `frint`, `fscaleb`,
`flogb` and the integer/FP conversions. `fsel` doubles from 1 to 2 IPC. `fcmp`
latency falls from 2 to 1 cycle for all 22 predicates and both widths.

FCC moves: `movcf2gr` falls from 7 to 2 cycles and `movgr2cf` from 15 to 2,
so the closed round trip drops from 22 to 4 cycles; throughput rises from
0.14/0.07 to 1 IPC.

Integer and memory: Indexed loads `ldx.*` double from 1 to 2 IPC, stores
`st.*` from 1 to 2 IPC, the indexed FP load `fldx.*` from 1 to 2 IPC and the FP
stores `fst.*`/`fstx.*` from 1 to 2 IPC. `ld.d`/`ldptr.d` gain a 3-cycle
address path (the ALU path stays 4 cycles). `bstrins`, `bytepick` and `alsl`
double from 2 to 4 IPC.

Branches: A not-taken conditional branch doubles from 1 to 2 IPC.

Atomics: The normal AMOs fall from 15 to 13 cycles, so throughput rises
from 0.067 to 0.077 IPC; the `_db` forms rise from 15 to 16 cycles, so
throughput drops from 0.067 to 0.063 IPC. `sc.d`/`sc.w` throughput drops from
0.071 to 0.067 IPC (14 -> 15 cycles).

System: `cpucfg` slows from 8 to 11 cycles and from 1 to
0.09 IPC (it traps on every execution). `rdtime.d`, `rdtimeh.w` and `rdtimel.w`
rise from 0.09 to 1 IPC with `rj == $0` and 0.5 IPC otherwise.

CRC: The CRC unit is the largest single change: `crc.w.b.w`/`.h`/`.w`/`.d`
and their `crcc` forms fall from 5/7/11/19 to 1 cycle and rise from
0.29/0.22/0.15/0.10 to 2 IPC.

### LSX

312 instructions double from 2 to 4 IPC: the simple integer and FP ALU ops
(add/sub, logic, shifts, compare, min/max, average, rotate). Another 109 double
from 1 to 2 IPC (widening/narrowing shifts, the `vfcvt`/`vffint`/`vftint`
conversions, `vldx`), and the vector stores `vst`/`vstelm`/`vstx` do the same.

`vfadd`/`vfsub` fall from 5 to 3 cycles and `vrotr`/`vrotri` from 2 to 1.

### LASX

LASX mirrors LSX: 336 instructions from 2 to 4 IPC, 109 from 1 to 2 IPC
(widening/narrowing, conversions, `xvldx`), and the vector stores
`xvst`/`xvstelm`/`xvstx` from 1 to 2 IPC. `xvfadd`/`xvfsub` fall from 5 to 3
cycles, `xvrotr`/`xvrotri` from 2 to 1, and the ten `xvset*`/`xvseteqz`/
`xvsetnez` from 4 to 3 cycles. `xvpermi.q` doubles
from 2 to 4 IPC.

### LBT

`x86mttop` drops from 4 to 1 IPC and `movscr2gr` from 2 to 1 IPC.
