# Floating-point division, square root and reciprocal

The floating-point divide, square root, reciprocal-square-root and reciprocal
units all have operand-dependent latency. They share one digit-time framework,
but they do not all produce the same intermediate latency ladders.

## Instructions covered

Scalar:

- Division: `fdiv.s`, `fdiv.d`
- Square root: `fsqrt.s`, `fsqrt.d`
- Reciprocal square root: `frsqrt.s`, `frsqrt.d`
- Reciprocal: `frecip.s`, `frecip.d`

Vector (LSX and LASX behave the same for the same precision):

- `vfdiv.s`, `vfdiv.d`, `xvfdiv.s`, `xvfdiv.d`
- `vfsqrt.s`, `vfsqrt.d`, `xvfsqrt.s`, `xvfsqrt.d`
- `vfrsqrt.s`, `vfrsqrt.d`, `xvfrsqrt.s`, `xvfrsqrt.d`
- `vfrecip.s`, `vfrecip.d`, `xvfrecip.s`, `xvfrecip.d`

The approximate instructions `frecipe.*` and `frsqrte.*` are fixed 5-cycle
operations and are not part of this variable-latency model.

## Shared notation and recipes

```text
M = 52 for double, 23 for single
D = ceil(M / 4)                      # maximum 4-bit digits: 13 double, 6 single

last_frac_bit(z)                     # least-significant 1 of normalized fraction; 0 for power of two
is_subnormal(x)                      # exponent field is zero, fraction != 0
is_special(x)                        # 0, Inf, NaN (and invalid input for sqrt/rsqrt)
is_exact_representable(z)            # z is exactly a finite value of this format
is_next_above_power_of_two(x)        # normalized fraction is one ulp: 1 + 2^-M
result_overflows_or_underflows(z)

vector_latency(lane_L, precision, vector_bits):
    chunks = vector_bits / 64            # 2 for LSX, 4 for LASX
    if precision == double:
        # one 64-bit lane per chunk; chunks run in parallel
        return max(lane_L)               # also equals scalar L for equal lanes
    # two 32-bit lanes per 64-bit chunk, serialized with 5 shared cycles
    return max(lane_L[2*g] + lane_L[2*g+1] - 5 for g in range(chunks))
```

The vector units follow the same 64-bit-chunk pattern as the integer divider:
LSX has two 64-bit chunks and LASX has four, and the chunks run in parallel.
Inside a 64-bit chunk:

- a double-precision lane occupies the whole chunk, so the chunk latency is that
  lane's scalar latency;
- a single-precision chunk contains two 32-bit lanes which are serialized
  through the same divider datapath, sharing 5 cycles of setup/rounding:
  `L_chunk = L(lane_a) + L(lane_b) - 5`.

Zero/special lanes are not skipped; each single lane still contributes its own
scalar latency (8 cycles for the `0/Inf/NaN` class, 11 for `frsqrt`), which is
why two zero single lanes take `8 + 8 - 5 = 11` cycles.

This also describes mixed-lane operands, not just uniform ones.  On LA664:
`vfdiv.s` with one exact lane and one zero lane takes `10 + 8 - 5 = 13` cycles;
two exact lanes take `10 + 10 - 5 = 15`; putting one exact lane in each of the
two chunks still takes 13 (`max(13,13)`).  The same checks hold for
`vfsqrt.s`/`vfrecip.s` (`13` and `15`) and `vfrsqrt.s` (`15 + 11 - 5 = 21`
for exact+zero, `15 + 15 - 5 = 25` for both exact).  For double precision,
`vfdiv.d` with one or both 64-bit chunks active is 10 cycles in both cases.

**Vector chunk organization (shared by all four vector units)**

```mermaid
flowchart LR
  V["vector operand register<br/>LSX 128-bit or LASX 256-bit"] --> S["split into 64-bit chunks"]
  subgraph CH [parallel 64-bit chunks]
    direction TB
    C0["chunk 0 datapath"]
    C1["chunk 1 datapath"]
    C2["chunk 2 datapath<br/>LASX only"]
    C3["chunk 3 datapath<br/>LASX only"]
  end
  S --> C0
  S --> C1
  S --> C2
  S --> C3
  C0 --> M["result merge<br/>instruction latency = max over chunks"]
  C1 --> M
  C2 --> M
  C3 --> M
  M --> OUT["vector result"]

  subgraph INSIDE [Inside one 64-bit chunk]
    direction LR
    L["lane slots<br/>double: one 64-bit lane<br/>single: two 32-bit lanes"]
    D["double lane path<br/>L_chunk = L_lane"]
    G["single lane pair<br/>serial through shared datapath<br/>L_chunk = L_a + L_b - 5"]
    L --> D
    L --> G
  end
```

The `cases` arrays in the JSON are reproducible sample points, not exhaustive
classifications.  The main recipes used to provoke the measured classes are:

| class | recipe |
| --- | --- |
| `0`, `Inf`, `NaN` input | dividend or input `0`, divisor `1.0`; a fixed point |
| overflow or underflow | dividend `max`, divisor `minnorm`; needs the reset helper |
| exact | `1.0/1.0`, `sqrt(1.0)`, `rsqrt(1.0)`, `1/1.0`; all fixed points |
| exact, subnormal operand | `maxsub/maxsub`, `sqrt(2^-1024)`, `1/2^-1023` |
| inexact | divisor chain started at `3.0`, `sqrt(2.0)`, `rsqrt(2.0)`, `1/3.0` |
| inexact, subnormal operand | `1.0/maxsub`, `sqrt(maxsub)`, `rsqrt(maxsub)`, `1/maxsub` |
| tiny inexact result (single) | `1.0/max` |
| one ulp above a power of two (`rsqrt`) | `1+2^-52` double, `1+2^-23` single |

Three effects shift the digit counts:

- a `0`, `Inf` or `NaN` input short-circuits the unit;
- a quotient or root that overflows to `Inf` or underflows to zero is detected
  early and is cheaper than a normal inexact result;
- a subnormal operand costs one extra digit time, while a tiny inexact
  **result** in single precision saves one cycle instead.

## Division

### Measurements

Scalar:

```text
                0/Inf/NaN  ovf/unf  exact  exact+subnormal  inexact  inexact+subnormal
fdiv.s              8        9       10          11           16          17
fdiv.d              8        9       10          11           23          24
```

Vector:

```text
                        0/Inf/NaN  ovf/unf  exact  exact+subnormal  inexact  inexact+subnormal
vfdiv.d, xvfdiv.d           8        9       10          11           23          24
vfdiv.s, xvfdiv.s          11       13       15          17           27          29
```

For a terminating quotient `1 + 2^-k` the scalar double latency is

```text
k:       1  2  3  4  6  8 12 16 20 24 28 32 36 40 44 48 52
fdiv.d: 10 10 11 11 11 12 13 14 15 16 17 18 19 20 21 22 23
```

which is `10 + max(0, ceil((k-2)/4))`: one cycle per additional 4-bit
quotient digit.  `fdiv.s` has the same staircase over 10-16 cycles.  The
vector double forms match the scalar double values; the vector single forms
follow `2*scalar - 5` over the same ladder (15-27 cycles).  The exact and
inexact cases in the JSON are the endpoints of this ladder, not its only
possible values.

### Hardware sketch

```mermaid
flowchart LR
  X["normalize dividend and divisor<br/>mantissa / exponent / sign"] --> DET["special detect<br/>0, Inf, NaN, overflow, underflow, subnormal"]
  DET --> R["R: remainder register"]
  B["divisor mantissa register"] --> ALU["radix-16 trial subtract / select<br/>R - k*D, k in 0..15<br/>4 quotient bits per cycle"]
  R --> ALU
  ALU -->|remainder| RF["R_next align / shift"]
  RF -->|feedback| R
  ALU -->|digit bits 3..0| Q["Q: quotient shift register"]
  ALU -->|remainder zero| STOP["exact termination controller"]
  STOP -.->|stops recurrence| ALU
  Q --> RND["round / normalize / sign fix-up"]
  RF -->|remainder| RND
  DET -->|special exit| OUT["result"]
  RND --> OUT
```

The timings are consistent with a radix-16 digit-recurrence divider that
produces four quotient bits per cycle:

- 10 cycles of fixed/setup and final rounding work around the recurrence,
- one cycle per complete 4-bit quotient digit,
- an early exit when the remainder becomes zero, giving the terminating ladder,
- an overflow/underflow early detector (9 cycles in the normal case),
- a one-digit penalty when an input is subnormal,
- a separate single-precision vector pass that takes `2*scalar - 5` cycles.

The divider works on normalized mantissas.  A quotient that terminates after
`k` fractional bits stops when the remainder is zero; an inexact quotient runs
all `D` digits.  The exact classes in the JSON use simple powers of two as
fixed points; intermediate `k` values are reached by dividing `1+2^-k` by 1.0
(or by alternating division by `2.0` and `0.5`).

### Pseudocode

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
        L -= 1                                  # tiny inexact result
    if is_subnormal(x) or is_subnormal(y):
        L += 1
    return L
```

For scalar instructions use this `L` directly.  For a vector instruction compute
`L` per lane and apply the shared chunk rule: double takes the per-chunk lane
latency (the max over lanes); single serializes the two lanes in each 64-bit
chunk as `L_a + L_b - 5`, then takes the max over chunks.

### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `fdiv.s` | 8-17 | `10 + D`, `D = 6` |
| `fdiv.d` | 8-24 | `10 + D`, `D = 13` |
| `vfdiv.d`, `xvfdiv.d` | 8-24 | same as scalar double |
| `vfdiv.s`, `xvfdiv.s` | 11-29 | `2*scalar - 5` |

The minimum is the `0`/`Inf`/`NaN` input class; the maximum is the inexact
class with a subnormal operand.

## Square root

### Measurements

Scalar:

```text
                0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
fsqrt.s             8       10          11           22          23
fsqrt.d             8       10          11           36          37
```

Vector:

```text
                        0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
vfsqrt.d, xvfsqrt.d         8       10          11           36          37
vfsqrt.s, xvfsqrt.s        11       15          17           39          41
```

For an exact root `(1+2^-k)^2`, whose square root is `1+2^-k`, the latency
walks the exact-root ladder: `fsqrt.d` measured 10-23 cycles for k = 1..26
(inexact maximum 36), and `fsqrt.s` measured 10-15 cycles for k = 1..11
(inexact maximum 22).  Vector double matches the scalar values; vector single
matches `2*scalar - 5` (15-25 cycles on those exact roots, 39 maximum inexact).

### Hardware sketch

```mermaid
flowchart LR
  X["normalize radicand<br/>mantissa / exponent / sign"] --> DET["special detect<br/>0, Inf, NaN, subnormal"]
  DET --> R["R: radicand / remainder register"]
  R --> ALU["radix-4 root digit recurrence<br/>two digit times per 4-bit root digit"]
  ALU -->|remainder| RF["R_next align / shift"]
  RF -->|feedback| R
  ALU -->|root digit bits| Q["Q: root shift register"]
  ALU -->|remainder zero| STOP["exact-root termination controller"]
  STOP -.->|stops recurrence| ALU
  Q --> RND["round / normalize / sign fix-up"]
  RF -->|remainder| RND
  DET -->|special exit| OUT["result"]
  RND --> OUT
```

`fsqrt` uses two digit times per complete 4-bit root digit, so its fixed cost
is 10 cycles and its inexact path is `10 + 2*D`:

- exact binary squares terminate when the root remainder reaches zero,
- there is no overflow class because a square root cannot overflow,
- a subnormal input adds one digit time,
- scalar double and vector double have the same path,
- the single-precision vector form follows the same `2*scalar - 5` rule as
  division.

The recorded fixed-point exact sample is `sqrt(1.0)`.  The intermediate ladder
is reached with inputs `(1+2^-k)^2`; the root itself is `1+2^-k`, so the root
terminates after `k` fractional bits.

### Pseudocode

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

For vector forms, compute the per-lane scalar latency `L` and apply the shared 64-bit-chunk rule (double: one lane per chunk, max over chunks; single: two lanes per chunk, `L_a + L_b - 5`, then max over chunks).

### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `fsqrt.s` | 8-23 | `10 + 2*D`, `D = 6` |
| `fsqrt.d` | 8-37 | `10 + 2*D`, `D = 13` |
| `vfsqrt.d`, `xvfsqrt.d` | 8-37 | same as scalar double |
| `vfsqrt.s`, `xvfsqrt.s` | 11-41 | `2*scalar - 5` |

The exact-root ladder spans 10-23 cycles (`fsqrt.d`) or 10-15 (`fsqrt.s`) for
the representable exact squares tested; the maximum is the inexact result with
a subnormal operand.

## Reciprocal square root

### Measurements

Scalar:

```text
                0/Inf/NaN  exact  exact+subnormal  one ulp above  inexact  inexact+subnormal
frsqrt.s            11      15          16               27            33          34
frsqrt.d            11      15          16               41            54          55
```

Vector:

```text
                        0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
vfrsqrt.d, xvfrsqrt.d       11      15          16           54          55
vfrsqrt.s, xvfrsqrt.s       17      25          27           61          63
vfrsqrt.s intermediate class (one ulp above a power of two): 49
```

`frsqrt` has intermediate values even for inexact results.  On an input
`(1+2^-k)^2`, where `sqrt(x)` is `1+2^-k` but `1/sqrt(x)` is inexact,
`frsqrt.d` measured 28-41 cycles for k = 1..26 and `frsqrt.s` 21-26 cycles for
k = 1..11.  The separate one-ulp-above-power-of-two input (`1+2^-52` double,
`1+2^-23` single) gives 41/27 cycles.  Vector double matches the scalar
values; vector single matches `2*scalar - 5` (37-47 cycles on those near-square
inputs, 49 for the one-ulp class, and 61 maximum inexact).

### Hardware sketch

```mermaid
flowchart LR
  X["normalize operand x<br/>mantissa / exponent / sign"] --> CLS["classifier / FSM<br/>power-of-four, near-square, one ulp above pow2, general"]
  CLS --> R["R: radicand / remainder register"]
  R --> ALU["radix-16 recurrence<br/>three digit times per 4-bit digit"]
  ALU -->|remainder| RF["R_next align / shift"]
  RF -->|feedback| R
  ALU -->|digit bits 3..0| Q["Q: result shift register"]
  CLS -->|exact power of four| E["exact path"]
  CLS -->|near-square| N["near-square ladder<br/>15 + D + root digit cost"]
  CLS -->|one ulp above pow2| U["early class<br/>15 + 2*D"]
  CLS -->|general inexact| G["full inexact<br/>15 + 3*D"]
  Q --> MUX["path select / round"]
  RF -->|remainder| MUX
  E --> MUX
  N --> MUX
  U --> MUX
  G --> MUX
  MUX --> OUT["result"]
```

`frsqrt` uses three digit times per complete 4-bit digit, so its long path is
`15 + 3*D`:

- exact results occur for powers of four, with 15 cycles base,
- an input whose square root terminates but whose reciprocal is inexact forms
  the near-square ladder (`15 + D` plus the root's digit cost),
- one ulp above a power of two is a distinct early class (`15 + 2*D`),
- any other inexact input takes the full `15 + 3*D` path,
- a subnormal input adds one digit time; scalar double and vector double match,
  and vector single uses `2*scalar - 5`.

This is visibly different from `fdiv` and `fsqrt`: the unit's intermediate
ladder is present even when the final reciprocal square root is inexact, so it
cannot be modeled as only an exact/inexact pair.

### Pseudocode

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

For vector forms, compute the per-lane scalar latency `L` and apply the shared 64-bit-chunk rule (double: one lane per chunk, max over chunks; single: two lanes per chunk, `L_a + L_b - 5`, then max over chunks).

### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `frsqrt.s` | 11-34 | `15 + 3*D`, `D = 6` |
| `frsqrt.d` | 11-55 | `15 + 3*D`, `D = 13` |
| `vfrsqrt.d`, `xvfrsqrt.d` | 11-55 | same as scalar double |
| `vfrsqrt.s`, `xvfrsqrt.s` | 17-63 | `2*scalar - 5` |

The exact class is 15 cycles (25 vector single), the near-square and one-ulp
classes fill 28-41 (`frsqrt.d`) or 21-26 (`frsqrt.s`), and the maximum is the
inexact result with a subnormal operand.

## Reciprocal

### Measurements

Scalar:

```text
                0/Inf/NaN  exact  exact+subnormal  tiny inexact  inexact  inexact+subnormal
frecip.s            8       10          11             15          16          17
frecip.d            8       10          11             —           23          24
```

Vector:

```text
                        0/Inf/NaN  exact  exact+subnormal  tiny inexact  inexact  inexact+subnormal
vfrecip.d, xvfrecip.d       8       10          11             —           23          24
vfrecip.s, xvfrecip.s      11       15          17             25          27          29
```

No intermediate digit ladder was observed for `frecip`.  A finite binary
reciprocal requires a power-of-two input: the exact path is 10 cycles for both
scalar precisions (15 vector single), and all other tested inputs take the full
inexact path (23/16 scalar double/single, 23/27 vector double/single).  The
tiny-inexact single-precision case (15 cycles scalar, 25 vector single) is a
separate early-result path, not a partial digit ladder.

### Hardware sketch

```mermaid
flowchart LR
  X["normalize operand x<br/>mantissa / exponent / sign"] --> DET["special detect and classification<br/>0, Inf, NaN, subnormal, power of two"]
  ONE["constant dividend mantissa<br/>1.0"] --> ALU["radix-16 reciprocal recurrence<br/>4 quotient bits per cycle"]
  R["R: remainder register"] --> ALU
  ALU -->|remainder| RF["R_next align / shift"]
  RF -->|feedback| R
  ALU -->|digit bits 3..0| Q["Q: quotient shift register"]
  DET -->|power of two| EX["exact path<br/>10 cycles"]
  DET -->|other inexact| IN["full inexact path<br/>10 + D cycles"]
  DET -->|tiny single result| TINY["early tiny-result path"]
  Q --> MUX["path select / round / sign fix-up"]
  RF -->|remainder| MUX
  EX --> MUX
  IN --> MUX
  TINY --> MUX
  MUX --> OUT["result"]
```

`frecip` has one input operand and the same one-digit-time maximum as division,
but its exactness condition is much narrower:

- exact finite reciprocal only for a power-of-two input,
- powers of two terminate immediately at 10 cycles,
- a subnormal power-of-two input adds one digit time (11 cycles),
- every non-power-of-two input runs the full `10 + D` inexact path,
- a tiny inexact single-precision result is detected one cycle early,
- vector double matches scalar double; vector single uses `2*scalar - 5`.

Unlike `fdiv`, there are no intermediate terminating results between the
power-of-two exact point and the full inexact path, so no intermediate ladder
branch is needed.

### Pseudocode

```text
frecip_cycles(x, precision):
    if is_special(x):
        return 8
    if is_exact_representable(1 / x):           # finite reciprocal => power of two
        L = 10
    else:
        L = 10 + D                              # full inexact path
        if precision == single and is_subnormal(1 / x):
            L -= 1                              # tiny inexact result
    if is_subnormal(x):
        L += 1
    return L
```

For vector forms, compute the per-lane scalar latency `L` and apply the shared 64-bit-chunk rule (double: one lane per chunk, max over chunks; single: two lanes per chunk, `L_a + L_b - 5`, then max over chunks).

### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `frecip.s` | 8-17 | `10 + D`, `D = 6` |
| `frecip.d` | 8-24 | `10 + D`, `D = 13` |
| `vfrecip.d`, `xvfrecip.d` | 8-24 | same as scalar double |
| `vfrecip.s`, `xvfrecip.s` | 11-29 | `2*scalar - 5` |

The minimum is the `0`/`Inf`/`NaN` input class; the maximum is the inexact
class with a subnormal operand.
