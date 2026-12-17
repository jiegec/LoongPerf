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

## Throughput model

Throughput is measured with eight independent instructions and reported as CPI,
which here is the initiation interval (II), not the latency.  The independent
lanes keep enough work in flight to expose the initiation interval rather than
the dependency-chain latency.  The three throughput classes are the zero/special
input, the short exact input (`1.0/1.0`, `sqrt(1.0)`, `rsqrt(1.0)`, `1/1.0`),
and the slowest class (usually a subnormal operand).

Comparing II with latency shows what overlaps:

- scalar FP units have II about one quarter to one fifth of latency
  (for example `fdiv.s` slow 17 cycles but II 3.75; `fdiv.d` 24 vs 5.5;
  `fsqrt.d` 37 vs 8.75), so roughly 4-5 scalar operations can be in flight.
  Front-end classification, normalize/pack, digit-recurrence stages and final
  rounding are separate stages; the digit recurrence still limits II in
  proportion to the operands' digit count.
- vector FP units have II about one half to one third of latency
  (`vfdiv.s` 29 vs 13.5; `vfdiv.d` 24 vs 11; `vfsqrt.d` 37 vs 17.5;
  `vfrsqrt.d` 55 vs 26.5), so about two vector operations overlap.  The
  64-bit chunks are parallel, while the per-chunk single/double recurrence
  (and the serialized pair of single-precision lanes) remains the throughput
  limiter.

Thus the non-overlappable part is the digit-recurrence/lane-serial engine that
determines II; setup, classification, unpack/pack and final rounding/sign
handling can overlap work from another instruction.  A completely serial unit
would have II equal to latency.

## Shared notation and recipes

```text
M = 52 for double, 23 for single
D = ceil(M / 4)                      # maximum 4-bit digits: 13 double, 6 single
E_min_subnormal = -1074 double, -149 single

last_frac_bit(z)                     # least-significant 1 of normalized fraction; 0 for power of two
is_subnormal(x)                      # exponent field is zero, fraction != 0
is_special(x)                        # 0, Inf, NaN (and invalid input for sqrt/rsqrt)
is_exact_representable(z)            # z is exactly a finite value of this format
is_next_above_power_of_two(x)        # normalized fraction is one ulp: 1 + 2^-M
result_overflows_or_underflows(z)

inexact_digits(result, precision):
    if is_subnormal(result):
        # subnormal result has fewer fraction bits before the minimum exponent
        avail = floor(log2(result)) - E_min_subnormal(precision)
        return max(0, ceil((avail - 1) / 4))
    return D
```

### Vector chunk organization

The vector units follow the same 64-bit-chunk pattern as the integer divider:
LSX has two 64-bit chunks and LASX has four, and the chunks run in parallel.
Inside a 64-bit chunk:

- a double-precision lane occupies the whole chunk, so the chunk latency is that
  lane's scalar latency;
- a single-precision chunk contains two 32-bit lanes which are serialized
  through the same divider datapath, sharing 5 cycles of setup/rounding:
  `L_chunk = L(lane_a) + L(lane_b) - 5`.

The instruction latency is the maximum over all 64-bit chunks:

```text
vector_chunk_latency(lane_L, precision, vector_bits):
    chunks = vector_bits / 64            # 2 for LSX, 4 for LASX
    if precision == double:
        return max(lane_L)               # one 64-bit lane per chunk
    # two 32-bit lanes per 64-bit chunk, serialized with 5 shared cycles
    return max(lane_L[2*g] + lane_L[2*g+1] - 5 for g in range(chunks))
```

Zero/special lanes are not skipped; each single lane still contributes its own
scalar latency (8 cycles for the `0/Inf/NaN` class, 11 for `frsqrt`), which is
why two zero single lanes take `8 + 8 - 5 = 11` cycles.  Mixed lanes follow the
same rule: `vfdiv.s` with one exact lane (10) and one zero lane (8) takes 13;
two exact lanes take 15; putting one exact lane in each of the two chunks still
takes 13.  The same checks hold for `vfsqrt.s`/`vfrecip.s` (13 and 15) and
`vfrsqrt.s` (21 and 25).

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

### Measurement recipes and common effects

The measured points below are reproducible sample points, not exhaustive
classifications.  The main operand recipes are:

| class | recipe |
| --- | --- |
| `0`, `Inf`, `NaN` input | dividend or input `0`, divisor `1.0`; fixed point |
| overflow or underflow | dividend `max`, divisor `minnorm`; needs reset helper |
| exact | `1.0/1.0`, `sqrt(1.0)`, `rsqrt(1.0)`, `1/1.0`; fixed points |
| exact, subnormal operand | `maxsub/maxsub`, `sqrt(2^-1024)`, `1/2^-1023` |
| inexact | divisor chain started at `3.0`, `sqrt(2.0)`, `rsqrt(2.0)`, `1/3.0` |
| inexact, subnormal operand | `1.0/maxsub`, `sqrt(maxsub)`, `rsqrt(maxsub)`, `1/maxsub` |
| tiny inexact result (subnormal result, both precisions) | `1.0/max`; `2^-k / max` walks the reduced-digit ladder |
| one ulp above a power of two (`rsqrt`) | `1+2^-52` double, `1+2^-23` single |

Three effects shift the digit counts:

- a `0`, `Inf` or `NaN` input short-circuits the unit;
- a quotient or root that overflows to `Inf` or underflows to zero is detected
  early and is cheaper than a normal inexact result;
- a subnormal operand costs one extra digit time, while a tiny **subnormal
  inexact result** needs fewer quotient digits in both precisions: the available
  fraction bits are `floor(log2(result)) - E_min_subnormal`, giving
  `max(0, ceil((avail - 1) / 4))` digits.  Single `1.0/max` uses 5 digits
  (15 cycles) instead of the full 6 (16); double `1.0/max` still needs 13
  digits (23), while `2^-1/max` uses 12 (22), `2^-10/max` uses 10 (20), and
  so on.  `fsqrt`/`frsqrt` cannot produce a nonzero subnormal result from a
  finite input, so this ladder only appears in division and reciprocal.

## Division

### Scalar

#### Measurements

```text
                0/Inf/NaN  ovf/unf  exact  exact+subnormal  inexact  inexact+subnormal
fdiv.s              8        9       10          11           16          17
fdiv.d              8        9       10          11           23          24
```

For a terminating quotient `1 + 2^-k` the double latency is

```text
k:       1  2  3  4  6  8 12 16 20 24 28 32 36 40 44 48 52
fdiv.d: 10 10 11 11 11 12 13 14 15 16 17 18 19 20 21 22 23
```

which is `10 + max(0, ceil((k-2)/4))`: one cycle per additional 4-bit quotient
digit.  `fdiv.s` has the same staircase over 10-16 cycles.  The exact and
inexact entries in the tables above are the endpoints of this ladder.

A subnormal inexact result has fewer available fraction bits and shortens the
ladder in both precisions.  For `fdiv.d`, `2^-k / max` gives
`23, 22, 22, 21, 20, 18, 15, 13, 11, 10` cycles for
k = 0, 1, 2, 5, 10, 20, 30, 40, 45, 49; for `fdiv.s`, `1/max` gives 15
instead of the full inexact 16.

#### Hardware sketch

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

The timings are consistent with a radix-16 digit-recurrence divider producing
four quotient bits per cycle: 10 cycles of fixed/setup and final rounding work,
one cycle per complete 4-bit quotient digit, early termination when the
remainder becomes zero, an overflow/underflow early detector (9 cycles in the
normal case), and a one-digit penalty for a subnormal input.

The divider works on normalized mantissas.  A terminating quotient stops when
the remainder becomes zero; an inexact normal result runs all `D` digits, while
an inexact subnormal result stops once the remaining bits are below the smallest
subnormal exponent.  The exact cases listed above use powers of two as fixed
points; intermediate `k` values are reached by dividing `1+2^-k` by 1.0 (or
alternating division by `2.0` and `0.5`).

#### Pseudocode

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
        digits = inexact_digits(x / y, precision)
    L = 10 + digits
    if is_subnormal(x) or is_subnormal(y):
        L += 1
    return L
```

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `fdiv.s` | 8-17 | `10 + D`, `D = 6` |
| `fdiv.d` | 8-24 | `10 + D`, `D = 13` |

The minimum is the `0`/`Inf`/`NaN` input class; the maximum is the inexact
class with a subnormal operand.

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `fdiv.s` | 1.5 | 2 | 3.75 |
| `fdiv.d` | 1.5 | 2 | 5.5 |

The II is roughly a quarter/fifth of latency (8/1.5, 10/2, 24/5.5), so several
scalar FP divides overlap.  LA464 has the same latency classes but longer
initiation intervals: 4.5/5.5/9 for `fdiv.s` and 4.5/5.5/12.5 for `fdiv.d`,
about three times slower.  The digit recurrence still sets the operand-
dependent II; only setup and rounding are fully hidden.

### Vector

#### Measurements

```text
                        0/Inf/NaN  ovf/unf  exact  exact+subnormal  inexact  inexact+subnormal
vfdiv.d, xvfdiv.d           8        9       10          11           23          24
vfdiv.s, xvfdiv.s          11       13       15          17           27          29
```

The vector double forms match scalar double.  The vector single forms follow
the shared chunk rule: with two lanes in a chunk of scalar latencies `L_a` and
`L_b`, `L_chunk = L_a + L_b - 5`; for equal lanes this is `2*scalar - 5`, so
exact is 15 and inexact is 27.  The terminating quotient ladder carries over
the same way (vector single 15-27 cycles).

#### Hardware sketch

The vector unit uses the shared 64-bit chunk organization above: two parallel
chunks in LSX, four in LASX.  A double lane occupies one complete chunk and
reuses the scalar radix-16 recurrence directly.  A single-precision chunk runs
two 32-bit lanes through the same single divider datapath serially, sharing 5
cycles of setup/rounding; the instruction latency is the maximum over chunks.
A zero/special lane still takes its scalar special path, and overflow/underflow,
remainder-zero termination and subnormal penalties apply per lane before the
chunk is formed.

#### Pseudocode

```text
vfdiv_latency(lane_x, lane_y, precision, vector_bits=128):
    lane_L = [fdiv_cycles(x, y, precision) for x, y in zip(lane_x, lane_y)]
    return vector_chunk_latency(lane_L, precision, vector_bits)
```

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `vfdiv.d`, `xvfdiv.d` | 8-24 | same as scalar double |
| `vfdiv.s`, `xvfdiv.s` | 11-29 | `2*scalar - 5` |

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `vfdiv.s`, `xvfdiv.s` | 4.5 | 6.5 | 13.5 |
| `vfdiv.d`, `xvfdiv.d` | 3 | 4 | 11 |

The II is about 2-2.5x smaller than latency (`vfdiv.s` 29/13.5, `vfdiv.d`
24/11), so about two vector divides overlap.  LA464 is closer on the vector
form (`vfdiv.d` 4.5/5.5/12.5 against 3/4/11) because it divides several lanes
per pass instead of widening the scalar datapath.  The chunks are parallel, but
each chunk's lane-serial recurrence remains the serialized resource.

## Square root

### Scalar

#### Measurements

```text
                0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
fsqrt.s             8       10          11           22          23
fsqrt.d             8       10          11           36          37
```

For an exact root `(1+2^-k)^2`, whose square root is `1+2^-k`, the exact-root
ladder spans 10-23 cycles for `fsqrt.d` (k = 1..26; inexact maximum 36) and
10-15 cycles for `fsqrt.s` (k = 1..11; inexact maximum 22).

#### Hardware sketch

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

`fsqrt` uses two digit times per complete 4-bit root digit: 10 cycles fixed,
and an inexact path of `10 + 2*D`.  Exact binary squares terminate when the root
remainder reaches zero; there is no overflow class, and a subnormal input adds
one digit time.  The fixed-point exact sample is `sqrt(1.0)`; intermediate
ladder inputs are `(1+2^-k)^2`.

#### Pseudocode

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

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `fsqrt.s` | 8-23 | `10 + 2*D`, `D = 6` |
| `fsqrt.d` | 8-37 | `10 + 2*D`, `D = 13` |

The exact-root ladder spans 10-23 (`fsqrt.d`) or 10-15 (`fsqrt.s`) cycles for
the representable exact squares tested; the maximum is the inexact result with
a subnormal operand.

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `fsqrt.s` | 1.5 | 2 | 5.25 |
| `fsqrt.d` | 1.5 | 2 | 8.75 |

Here too II is about one quarter/fifth of latency (`fsqrt.d` 37/8.75,
`fsqrt.s` 23/5.25), so roughly 4-5 independent square roots overlap.  The
radix-4 root recurrence still scales the II with the exact/inexact class;
setup/classification and final rounding overlap the next operation.

### Vector

#### Measurements

```text
                        0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
vfsqrt.d, xvfsqrt.d         8       10          11           36          37
vfsqrt.s, xvfsqrt.s        11       15          17           39          41
```

Vector double matches scalar double.  Vector single uses the chunk rule:
two single lanes in a chunk take `L_a + L_b - 5`; equal lanes reduce to
`2*scalar - 5` (exact 15, inexact 39).

#### Hardware sketch

The shared 64-bit chunk organization applies directly.  Each double chunk
reuses the scalar square-root recurrence.  Each single chunk runs its two
32-bit lanes serially through the same datapath with 5 shared setup/rounding
cycles; completion is the maximum over chunks.  Exact-root remainder-zero
termination and subnormal penalties apply per lane before the chunk latency is
formed.

#### Pseudocode

```text
vfsqrt_latency(lane_x, precision, vector_bits=128):
    lane_L = [fsqrt_cycles(x, precision) for x in lane_x]
    return vector_chunk_latency(lane_L, precision, vector_bits)
```

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `vfsqrt.d`, `xvfsqrt.d` | 8-37 | same as scalar double |
| `vfsqrt.s`, `xvfsqrt.s` | 11-41 | `2*scalar - 5` |

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `vfsqrt.s`, `xvfsqrt.s` | 4.5 | 6.5 | 19.5 |
| `vfsqrt.d`, `xvfsqrt.d` | 3 | 4 | 17.5 |

The II is about half the latency (`vfsqrt.d` 37/17.5, `vfsqrt.s` 41/19.5), so
about two vector square roots overlap.  Chunk parallelism helps the latency,
but each chunk's root recurrence and serialized single-lane pair are the
throughput-limiting serial work.

## Reciprocal square root

### Scalar

#### Measurements

```text
                0/Inf/NaN  exact  exact+subnormal  one ulp above  inexact  inexact+subnormal
frsqrt.s            11      15          16               27            33          34
frsqrt.d            11      15          16               41            54          55
```

On `(1+2^-k)^2`, where `sqrt(x)` is `1+2^-k` but `1/sqrt(x)` is inexact,
`frsqrt.d` measured 28-41 cycles for k = 1..26 and `frsqrt.s` 21-26 cycles for
k = 1..11.  The separate one-ulp-above-power-of-two input (`1+2^-52` double,
`1+2^-23` single) gives 41/27 cycles.

#### Hardware sketch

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

`frsqrt` uses three digit times per complete 4-bit digit, long path `15 + 3*D`.
Exact results occur for powers of four (base 15 cycles).  An input whose square
root terminates but whose reciprocal is inexact forms the near-square ladder
(`15 + D` plus the root's digit cost); one ulp above a power of two is a
separate early class (`15 + 2*D`); all other inexact inputs take the full path.
A subnormal input adds one digit time.  This intermediate behaviour is present
even when the final result is inexact, unlike `fdiv` and `fsqrt`.

#### Pseudocode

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

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `frsqrt.s` | 11-34 | `15 + 3*D`, `D = 6` |
| `frsqrt.d` | 11-55 | `15 + 3*D`, `D = 13` |

The exact class is 15 cycles; the near-square and one-ulp classes fill 28-41
(`frsqrt.d`) or 21-26 (`frsqrt.s`); the maximum is the inexact result with a
subnormal operand.

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `frsqrt.s` | 2.25 | 3.25 | 8 |
| `frsqrt.d` | 2.25 | 3.25 | 13.25 |

The II is about a quarter/fifth of latency (`frsqrt.d` 55/13.25, `frsqrt.s`
34/8), so several independent operations overlap.  The near-square and one-ulp
classes still change the digit recurrence time and hence II; classification
and final path selection/rounding are overlapped stages.

### Vector

#### Measurements

```text
                        0/Inf/NaN  exact  exact+subnormal  inexact  inexact+subnormal
vfrsqrt.d, xvfrsqrt.d       11      15          16           54          55
vfrsqrt.s, xvfrsqrt.s       17      25          27           61          63
vfrsqrt.s intermediate class (one ulp above a power of two): 49
```

Vector double matches scalar double.  Vector single follows the chunk rule;
equal lanes reduce to `2*scalar - 5`, so the near-square intermediate values
span 37-47 cycles, the one-ulp class is 49, and the maximum inexact is 61.

#### Hardware sketch

The shared 64-bit chunk organization applies: each chunk has the same
reciprocal-square-root recurrence and classifier.  Double uses one lane per
chunk; single serializes its two 32-bit lanes with 5 shared setup/rounding
cycles.  The near-square, one-ulp-above-power-of-two and full inexact paths are
selected per lane before the chunk latency is formed, and the instruction takes
the maximum over chunks.

#### Pseudocode

```text
vfrsqrt_latency(lane_x, precision, vector_bits=128):
    lane_L = [frsqrt_cycles(x, precision) for x in lane_x]
    return vector_chunk_latency(lane_L, precision, vector_bits)
```

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `vfrsqrt.d`, `xvfrsqrt.d` | 11-55 | same as scalar double |
| `vfrsqrt.s`, `xvfrsqrt.s` | 17-63 | `2*scalar - 5` |

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `vfrsqrt.s`, `xvfrsqrt.s` | 7.5 | 11.5 | 30.5 |
| `vfrsqrt.d`, `xvfrsqrt.d` | 4.5 | 6.5 | 26.5 |

The II is about half the latency (`vfrsqrt.d` 55/26.5, `vfrsqrt.s` 63/30.5), so
about two vector operations overlap.  The per-chunk three-digit-time recurrence
is the serialized throughput limit; classification and rounding overlap.

## Reciprocal

### Scalar

#### Measurements

```text
                0/Inf/NaN  exact  exact+subnormal  tiny inexact  inexact  inexact+subnormal
frecip.s            8       10          11             15          16          17
frecip.d            8       10          11             —           23          24
```

No intermediate terminating ladder was observed.  A finite binary reciprocal
requires a power-of-two input: the exact path is 10 cycles for both scalar
precisions.  All other normal inexact inputs take the full path (23/16 scalar
double/single).  The `frecip.s` tiny-inexact 15-cycle case is the
subnormal-result digit reduction: `1/max` gives a subnormal result with 21
available fraction bits (5 digits, 15 cycles).  The double `1/max` result has
50 available fraction bits, still 13 digits (23 cycles), and because `1/max`
is already the smallest finite reciprocal, double has no further tiny ladder.

#### Hardware sketch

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
  DET -->|subnormal inexact result| TINY["reduced-digit result path"]
  Q --> MUX["path select / round / sign fix-up"]
  RF -->|remainder| MUX
  EX --> MUX
  IN --> MUX
  TINY --> MUX
  MUX --> OUT["result"]
```

`frecip` has one input operand and the same one-digit-time maximum as division,
but exactness is narrow: only a power-of-two input terminates immediately at 10
cycles.  A subnormal power-of-two input adds one digit time (11 cycles).  A
normal inexact result runs the full `10 + D` path; an inexact subnormal result
uses the same reduced `inexact_digits` count as division.  Thus `frecip.s`
`1/max` drops to 15 cycles while `frecip.d` `1/max` remains 23.  Unlike `fdiv`,
there are no intermediate terminating results between the power-of-two exact
point and the full inexact path.

#### Pseudocode

```text
frecip_cycles(x, precision):
    if is_special(x):
        return 8
    if is_exact_representable(1 / x):           # finite reciprocal => power of two
        L = 10
    else:
        L = 10 + inexact_digits(1 / x, precision)
    if is_subnormal(x):
        L += 1
    return L
```

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `frecip.s` | 8-17 | `10 + D`, `D = 6` |
| `frecip.d` | 8-24 | `10 + D`, `D = 13` |

The minimum is the `0`/`Inf`/`NaN` input class; the maximum is the inexact
class with a subnormal operand.

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `frecip.s` | 1.5 | 2 | 3.75 |
| `frecip.d` | 1.5 | 2 | 5.5 |

`frecip` shares the divider initiation intervals with `fdiv`: II is about
one quarter/fifth of latency, so several independent reciprocals overlap.  The
power-of-two exact path bypasses digit recurrence work and shortens both
latency and II; all other inputs pay the full recurrence time.

### Vector

#### Measurements

```text
                        0/Inf/NaN  exact  exact+subnormal  tiny inexact  inexact  inexact+subnormal
vfrecip.d, xvfrecip.d       8       10          11             —           23          24
vfrecip.s, xvfrecip.s      11       15          17             25          27          29
```

Vector double matches scalar double.  Vector single follows the chunk rule;
equal lanes reduce to `2*scalar - 5` (exact 15, inexact 27, tiny inexact 25).

#### Hardware sketch

The shared 64-bit chunk organization applies: each chunk has the reciprocal
recurrence and the power-of-two/inexact/tiny-result selection.  Double uses one
lane per chunk; single serializes its two 32-bit lanes with 5 shared
setup/rounding cycles.  There is no intermediate digit ladder on either scalar
or vector; the result is still the maximum over chunks.

#### Pseudocode

```text
vfrecip_latency(lane_x, precision, vector_bits=128):
    lane_L = [frecip_cycles(x, precision) for x in lane_x]
    return vector_chunk_latency(lane_L, precision, vector_bits)
```

#### Cycle ranges

| instruction | range (cycles) | long path |
| --- | ---: | --- |
| `vfrecip.d`, `xvfrecip.d` | 8-24 | same as scalar double |
| `vfrecip.s`, `xvfrecip.s` | 11-29 | `2*scalar - 5` |

The minimum is the `0`/`Inf`/`NaN` input class; the maximum is the inexact
class with a subnormal operand.

#### Throughput

| instruction | zero operand | short/exact | slow/subnormal |
| --- | ---: | ---: | ---: |
| `vfrecip.s`, `xvfrecip.s` | 4.5 | 6.5 | 13.5 |
| `vfrecip.d`, `xvfrecip.d` | 3 | 4 | 11 |

`vfrecip` shares the divider initiation intervals with `vfdiv`: II is about
half the latency, so about two vector operations overlap.  The chunk-parallel
structure does not remove the per-chunk lane-serial recurrence bottleneck;
classification, path selection and rounding overlap as in the other vector
units.

