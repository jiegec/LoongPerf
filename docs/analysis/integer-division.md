# Integer division and remainder

The integer divider is shared by both divide and remainder operations and its
latency depends on the operand values.

## Instructions covered

Scalar:

- `div.w`, `div.wu`, `div.d`, `div.du`
- `mod.w`, `mod.wu`, `mod.d`, `mod.du`

Vector (LSX `v*` and LASX `xv*` are identical):

- `vdiv.b`, `vdiv.bu`, `vdiv.h`, `vdiv.hu`, `vdiv.w`, `vdiv.wu`, `vdiv.d`,
  `vdiv.du`
- `vmod.b`, `vmod.bu`, `vmod.h`, `vmod.hu`, `vmod.w`, `vmod.wu`, `vmod.d`,
  `vmod.du`
- `xvdiv.*`, `xvmod.*`

## Throughput model

Throughput is measured with eight independent instructions and reported as CPI;
for these units that is the **initiation interval (II)**, how many cycles
separate two operations.  It is not the latency.  An operation that is still in
the divider can overlap the setup, classification, rounding, or the next
instruction's work whenever the measured II is smaller than the latency.

For integer divide/remainder the scalar unit has no zero-operand shortcut, so
only two throughput classes are recorded.  The vector unit also has a zero
quotient class, and all rows below separate `div` / `mod`.

## Scalar divider

### Measurements

The divisor is 1 except where noted:

| operation | cycles |
| --- | ---: |
| `div.d 0 / 2` | 5 |
| `div.d 0 / 1` | 6 |
| `div.d 1 / 1` | 7 |
| `div.d 16 / 1` | 7 |
| `div.d 8 / 1` | 8 |
| `div.d 15 / 1` | 9 |
| `div.d 0x7fffffffffffffff / 1` | 38 |
| `div.d -2^63 / 1` | 8 |

The number of quotient bits matters, not the bit length of the operands.
`0x10 / 1` and `1 / 1` both take 7 cycles, but `0xf / 1` takes 9. A full
63-bit quotient takes 38 cycles, while `-2^63 / 1` takes only 8 because most
of its quotient bits are trailing zeros.

Let

```text
q = trunc(|dividend| / |divisor|)
```

For a nonzero quotient the divider works on magnitudes, so only `|q|` matters;
a zero quotient has a separate short path that also checks whether the divisor
is 1. The timing ignores trailing zero pairs of `q`: the unit normalizes in
2-bit steps, and the quotient bits are consumed two per cycle. Define

```text
q_bits = bit_length(q) - 2 * floor(ctz(q) / 2)
```

where `bit_length(q)` counts bits from the highest set bit down to bit 0 and
`ctz(q)` is the number of trailing zero bits. Thus `q_bits` is the span from
the highest to the lowest set bit of `q`, plus one if `ctz(q)` is odd.

For nonzero `q`:

```text
latency = 7 + floor(q_bits / 2)
```

Check the examples:

- `q = 16 = 0b10000`: `bit_length = 5`, `ctz = 4`, `q_bits = 1` → 7 cycles
- `q = 15 = 0b1111`: `bit_length = 4`, `ctz = 0`, `q_bits = 4` → 9 cycles
- `q = 8 = 0b1000`: `bit_length = 4`, `ctz = 3`, `q_bits = 2` → 8 cycles

If the quotient is zero, the unit takes a short path: 5 cycles, or 6 cycles
when the divisor is 1. This is why `0 / 2` is 5 and `0 / 1` is 6.

### Scalar hardware sketch

```mermaid
flowchart TB
  subgraph INPUT [Operand registers and special detect]
    R["R: remainder / dividend<br/>64/32-bit magnitude shift register<br/>load abs(a)"]
    D["D: divisor register<br/>abs(b), 64/32 bits"]
    S["sign(a), sign(b)<br/>q == 0, abs(b) == 1<br/>remainder-zero detect"]
  end

  subgraph DP [Radix-4 recurrence datapath]
    ALU["radix-4 subtract / select<br/>R - k*D, k in {0,1,2,3}<br/>2 quotient bits / cycle"]
    RN["R_next align / shift<br/>feedback remainder"]
    Q["Q: quotient register<br/>shift in digit bits 1..0"]
    OMUX["div / mod output MUX<br/>select Q or remainder<br/>result sign fix-up"]
  end

  subgraph CTL [Iteration control / FSM]
    FSM["load floor(q_bits / 2) iterations<br/>q_bits = bit_length(q) - 2*floor(ctz(q)/2)<br/>q == 0 bypass: 5 cycles (6 if abs(b) == 1)<br/>LA464 mod: stop when remainder == 0"]
  end

  R -->|partial dividend| ALU
  D -->|multiples 0, D, 2D, 3D| ALU
  ALU -->|remainder| RN
  RN -->|feedback| R
  ALU -->|digit bits 1..0| Q
  Q --> OMUX
  RN -->|remainder| OMUX
  OMUX --> OUT["result"]

  S -.-> FSM
  FSM -.->|register enables| R
  FSM -.->|digit select| ALU
  FSM -.->|output select| OMUX

  classDef reg fill:#ffffff,stroke:#2f405c,stroke-width:1.5px,color:#172133;
  classDef comb fill:#f2f6ff,stroke:#2f405c,stroke-width:1.5px,color:#172133;
  classDef ctrl fill:#f2f8f0,stroke:#52754a,stroke-width:1.5px,color:#172133;
  class R,D,Q,RN reg;
  class ALU,OMUX comb;
  class S,FSM ctrl;
```


The behavior is consistent with a magnitude divider that retires two quotient
bits per cycle (radix-4 digit selection), with a few cycles of setup and final
rounding/remainder handling around the recurrence:

- 5 cycles for the zero-quotient early exit,
- 7 cycles of fixed cost around the recurrence,
- 1 cycle per two effective quotient bits,
- 6 cycles instead of 5 when a zero dividend is divided by 1.

For `mod`, the same divider is used. On LA464 the remainder path can stop as
soon as the remainder becomes zero, which saves the last digit; this shows up
at the maxima of the unsigned widths (`mod.wu` 22 instead of 23, `mod.du` 38
instead of 39). LA664 reports the same latency for `div` and `mod`.

### Scalar pseudocode

```text
scalar_divmod_cycles(a, b, op, arch):        # b != 0
    q = trunc(|a| / |b|)
    r = |a| - q * |b|
    if q == 0:
        return 6 if |b| == 1 else 5
    q_bits = bit_length(q) - 2 * floor(ctz(q) / 2)
    if op == "mod" and arch == LA464 and r == 0:
        q_bits = max(0, q_bits - 1)
    return 7 + floor(q_bits / 2)
```

### Scalar cycle ranges

```text
                 div/mod LA664   div/mod LA464
.w signed          5-22            5-22
.w unsigned        5-23            5-22 (mod), 5-23 (div)
.d signed          5-38            5-38
.d unsigned        5-39            5-38 (mod), 5-39 (div)
```

### Throughput

| instruction | short quotient | widest quotient |
| --- | ---: | ---: |
| `div.w`, `mod.w` | 3.5 | 12 |
| `div.wu`, `mod.wu` | 3.5 | 12.5 |
| `div.d`, `mod.d` | 3.5 | 20 |
| `div.du`, `mod.du` | 3.5 | 20.5 |

The II is about half the dependent-chain latency: 3.5 against 7 cycles for a
one-digit quotient, and 20 against 38 for a full 64-bit signed quotient.  Thus
about two scalar divide operations can be in flight.  The quotient recurrence
is still the serialized resource — II grows with quotient width — while the
front-end and final rounding/sign handling do not occupy the recurrence for the
whole latency.  LA464 and LA664 have the same scalar integer initiation
intervals.

## Vector divider

### Measurements

Taking `vdiv.bu` with the maximum 8-bit quotient in contiguous active bytes
(all within one 64-bit group until 8 lanes, then both LSX groups):

| active byte lanes | cycles |
| ---: | ---: |
| 0 (zero dividend) | 29 |
| 1 | 34 |
| 2 | 39 |
| 4 | 49 |
| 8 | 69 |
| 16 | 69 |

`vmod.bu` with all lanes active takes 77 cycles, 8 more than `vdiv.bu`.
`2^40 / 1` as a 64-bit vector quotient takes only 11 cycles because the
effective quotient is a single bit.

Lanes in different 64-bit chunks are independent: putting one active byte in
each chunk (`lanes 0 and 8` of an LSX vector) still takes 34 cycles, the same
as one active byte; two active bytes in each chunk take 39 cycles, the same as
two active bytes in one chunk.  Within one 64-bit chunk the active lanes add
up serially, and mixed quotient lengths add individually: byte lanes with
quotients 255 and 1 take 37 cycles (`29 + 5 + 3`), while two 255-byte lanes
take 39 (`29 + 5 + 5`).

The vector divider processes each 64-bit chunk independently.  Let

```text
step  = 64 / width             # lane slots in one 64-bit chunk
chunks = vector_bits / 64      # 2 for LSX 128-bit, 4 for LASX 256-bit
```

For each lane, let `q_i` be the magnitude quotient.  Unlike the scalar unit,
the vector unit skips all trailing zero bits, so the effective quotient length
is

```text
span_i = 0 if q_i == 0 else bit_length(q_i) - ctz(q_i)
n_i    = floor(span_i / 4)     # complete four-bit quotient digits for that lane
```

Within one 64-bit chunk:

```text
L_chunk = 5 + step * 3
for each active lane i in the chunk (q_i != 0):
    L_chunk += 3 + n_i
if op == "mod" and the chunk has any active lane:
    L_chunk += step            # one extra digit for the remainder
```

The chunks run in parallel, so the instruction latency is the maximum over
the chunks:

```text
latency = max(L_chunk for each 64-bit chunk)
```

For all `step` lanes in a chunk active with the same span this reduces to

```text
latency = 5 + (64 / width) * (6 + floor(span / 4))     # + step for mod
```

### Vector hardware sketch

**Overall: parallel 64-bit chunks**

```mermaid
flowchart LR
  V["VJ / VK vector registers<br/>128-bit LSX or 256-bit LASX"] --> SPLIT["split into 64-bit chunks"]
  subgraph PAR [Parallel 64-bit chunks]
    direction TB
    C0["chunk 0 engine<br/>L0"]
    C1["chunk 1 engine<br/>L1"]
    C2["chunk 2 engine<br/>L2, LASX only"]
    C3["chunk 3 engine<br/>L3, LASX only"]
  end
  SPLIT --> C0
  SPLIT --> C1
  SPLIT --> C2
  SPLIT --> C3
  C0 --> MERGE["output merge<br/>latency = max(L0, L1, L2, L3)"]
  C1 --> MERGE
  C2 --> MERGE
  C3 --> MERGE
  MERGE --> OUT["vector result"]

  classDef reg fill:#ffffff,stroke:#2f405c,stroke-width:1.5px,color:#172133;
  classDef comb fill:#f2f6ff,stroke:#2f405c,stroke-width:1.5px,color:#172133;
  class C0,C1,C2,C3 reg;
  class SPLIT,MERGE comb;
```

**Inside one 64-bit chunk: serialized lane slots**

```mermaid
flowchart TB
  CR["64-bit chunk register<br/>slot 0, slot 1, ... slot step-1<br/>step = 64/width: 8 / 4 / 2 / 1"] --> SCHED["serial lane scheduler / slot counter<br/>slot 0 to slot 1 to ... slot step-1<br/>one slot at a time; idle slots skipped"]

  subgraph SHARED [Shared divider datapath reused for one active lane at a time]
    direction LR
    LMX["lane-slot MUX<br/>select current slot"]
    R["R: remainder / dividend"]
    D["D: divisor"]
    ALU["radix-16 subtract / select<br/>R - k*D, k in 0..15<br/>4 quotient bits / cycle"]
    RN["R_next align / shift"]
    Q["Q: quotient shift"]
    OM["chunk output MUX<br/>div / mod + sign"]
    LMX --> R
    LMX --> D
    R --> ALU
    D --> ALU
    ALU -->|remainder| RN
    RN -->|feedback| R
    ALU -->|digit bits 3..0| Q
    Q --> OM
    RN -->|remainder| OM
  end

  SCHED -->|current slot only| LMX
  FSM["lane-slot FSM / counter<br/>active slot i takes 3 + floor(span_i/4) cycles<br/>then advance; idle slot skipped<br/>mod: + one digit after last active slot"] -.-> SCHED
  FSM -.-> ALU
  FSM -.-> OM

  classDef reg fill:#ffffff,stroke:#2f405c,stroke-width:1.5px,color:#172133;
  classDef comb fill:#f2f6ff,stroke:#2f405c,stroke-width:1.5px,color:#172133;
  classDef ctrl fill:#f2f8f0,stroke:#52754a,stroke-width:1.5px,color:#172133;
  class CR,R,D,Q,RN reg;
  class LMX,ALU,OM comb;
  class SCHED,FSM ctrl;
```

The timings are consistent with each 64-bit chunk having one width-configurable
lane-serial divider engine: a radix-16 (four-bit digit) divider that processes
its `64/width` lane slots serially.  LSX has two such chunks in parallel and
LASX has four; chunks do not wait for each other, and the two 128-bit halves
of an LSX register are not serialized.

- Each active lane in a chunk contributes `3 + n_i` cycles.
- Idle lanes (zero quotient) add no digit work, only the fixed
  `3`-cycle-per-slot part in the base `5 + step*3`.
- The per-lane contribution saturates naturally because one chunk has only
  `step = 64/width` slots; adding active lanes in other chunks does not
  increase the maximum chunk cost.
- `mod` needs one extra four-bit digit in each chunk with an active lane.

The measurements cannot distinguish one shared configurable 64-bit engine from
separate specialized engines inside the same chunk, but the behavior is one
serial lane at a time per 64-bit chunk, not one parallel divider per lane.

Within a 64-bit chunk, one active lane is processed at a time through the same
divider datapath.  The slot counter holds slot `i`, the lane MUX places that
lane's dividend/divisor into `R` and `D`, the ALU runs for `3 + floor(span_i/4)`
cycles, and only then does the slot counter advance to the next active slot;
idle slots are skipped without running the recurrence.

Some concrete consequences:

- `vdiv.bu`, 8 active bytes in one chunk, each quotient 255:
  `29 + 8*(3 + 2) = 69` cycles.
- `vdiv.bu`, one active byte: `29 + (3 + 2) = 34` cycles.
- `vdiv.d`, quotient `2^40`: `span = 1`, `n = 0`, one active slot in a chunk:
  `8 + 3 = 11` cycles.
- `vmod.bu`, all lanes active: `vdiv.bu` worst case 69 plus `step = 8`
  = 77 cycles.

`mod` adds one digit because the remainder needs the last digit that the
quotient path can discard — 1, 2, 4, or 8 cycles per active chunk depending on
element width.

LA464 and LA664 use the same vector model and agree on every vector range:
29-61 for `.b`, 17-41 for `.h`, 11-31 for `.w`, 8-26 for `.d` for `div`;
the `mod` ranges are one digit higher (29-69, 17-45, 11-33, 8-27).

### Vector pseudocode

```text
vector_divmod_cycles(dividends, divisors, width, op, vector_bits):
    step = 64 // width
    chunks = vector_bits // 64
    latency = 0
    for chunk in 0 .. chunks-1:
        L = 5 + step * 3
        active = false
        for lane i in chunk*step .. (chunk+1)*step-1:
            q = trunc(|dividend_i| / |divisor_i|)
            if q != 0:
                active = true
                span = bit_length(q) - ctz(q)
                L += 3 + floor(span / 4)
        if op == "mod" and active:
            L += step
        latency = max(latency, L)
    return latency
```

### Vector cycle ranges

For all lanes active:

| element | `step` | `div` signed | `div` unsigned | `mod` signed | `mod` unsigned |
| --- | ---: | ---: | ---: | ---: | ---: |
| `.d` (64-bit) | 1 | 8-26 | 8-27 | 8-27 | 8-28 |
| `.w` (32-bit) | 2 | 11-31 | 11-33 | 11-33 | 11-35 |
| `.h` (16-bit) | 4 | 17-41 | 17-45 | 17-45 | 17-49 |
| `.b` (8-bit) | 8 | 29-61 | 29-69 | 29-69 | 29-77 |

The lower endpoint is the zero-quotient path (`5 + step*3`); the upper endpoint
is the full-width quotient in every active lane.

For partially active vectors, only the busiest 64-bit chunk matters.  The
measured maximum-width values for contiguous active lanes are:

```text
             1 lane   2 lanes  4 lanes  8 lanes  16 lanes
vdiv.bu        34       39       49       69        69
vdiv.hu        24       31       45       45        —
vdiv.wu        22       33       33       —         —
vdiv.du        27       27       —        —         —
```

If the active lanes are spread across chunks, use the per-chunk maximum rather
than the total count: one active byte in each LSX chunk still gives 34 cycles.

### Throughput

| instruction (`div` / `mod`) | zero quotient | short quotient | widest quotient |
| --- | ---: | ---: | ---: |
| `vdiv.b` / `vmod.b` | 13.5 | 25.5 / 29.5 | 29.5 / 33.5 |
| `vdiv.bu` / `vmod.bu` | 13.5 | 25.5 / 29.5 | 33.5 / 37.5 |
| `vdiv.h` / `vmod.h` | 7.5 | 13.5 / 15.5 | 19.5 / 21.5 |
| `vdiv.hu` / `vmod.hu` | 7.5 | 13.5 / 15.5 | 21.5 / 23.5 |
| `vdiv.w` / `vmod.w` | 4.5 | 7.5 / 8.5 | 14.5 / 15.5 |
| `vdiv.wu` / `vmod.wu` | 4.5 | 7.5 / 8.5 | 15.5 / 16.5 |
| `vdiv.d` / `vmod.d` | 3 | 4.5 / 5 | 12 / 12.5 |
| `vdiv.du` / `vmod.du` | 3 | 4.5 / 5 | 12.5 / 13 |

The vector II is also roughly half the latency (for example `vdiv.bu` zero
quotient 13.5 against 29 cycles, widest quotient 33.5 against 69; `vdiv.d`
zero 3 against 8, widest 12 against 26), so about two vector divide operations
can be in flight.  The 64-bit chunks execute in parallel, but each chunk's
lane-serial recurrence is the throughput bottleneck: II grows with the number
of active lanes and quotient digits.  Setup/classification and result
merging/rounding can overlap another instruction, while the lane recurrence
cannot be shared by two active operations at once.

