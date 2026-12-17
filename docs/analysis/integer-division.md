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

The divider works on magnitudes, so only `|q|` matters. The timing ignores
trailing zero pairs of `q`: the unit normalizes in 2-bit steps, and the
quotient bits are consumed two per cycle. Define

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

## Vector divider

### Measurements

Taking `vdiv.bu` with the maximum 8-bit quotient in every active byte:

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

The vector divider processes quotient digits across the active lanes. The
element width `width` is one of 64, 32, 16, or 8, and

```text
step = 64 / width
```

is the number of lanes in one saturation group. For each lane, let `q_i` be
the magnitude quotient. The effective quotient length is the span from the
highest to the lowest set bit:

```text
span_i = 0 if q_i == 0 else bit_length(q_i) - ctz(q_i)
```

Unlike the scalar unit, the vector unit skips all trailing zero bits, not just
pairs. The number of complete four-bit quotient digits is

```text
n = floor(max(span_i over active lanes) / 4)
```

The active-lane count is capped at `step`, because once 64 bits of dividend
are active the remaining lanes are free:

```text
active = min(count(q_i != 0), step)
```

The resulting latency is

```text
if active == 0:
    latency = 5 + step * 3
else:
    latency = 5 + step * 3 + active * (3 + n)
    if op == "mod":
        latency += step
```

For all `step` lanes active this is the same as

```text
latency = 5 + (64 / width) * (6 + floor(span / 4))     # + step for mod
```

### Vector hardware sketch

The vector unit behaves like a lane-parallel radix-16 (four-bit digit)
divider with a 64-bit active-lane group:

- each active lane contributes one `(3 + n)` term,
- the contribution saturates after `step = 64/width` lanes,
- idle lanes (zero quotient) cost no digit work,
- `mod` needs one extra four-bit digit for the remainder,
- LSX and LASX are identical; LASX simply has more lanes in the same
  saturation group, and the two 128-bit halves are not serialized.

Some concrete consequences:

- `vdiv.bu` with the 8-lane saturation group active and an 8-bit quotient:
  `5 + 8*3 + 8*(3 + floor(8/4)) = 69` cycles (16 active lanes also cost 69).
- `vdiv.bu` with one active byte lane: `29 + (3 + 2) = 34` cycles.
- `vdiv.d` with quotient `2^40`: `span = 1`, `n = 0`, one active lane:
  `5 + 1*3 + 1*3 = 11` cycles.
- `vmod.bu` with all lanes active: `vdiv.bu` worst case 69 plus `step = 8`
  = 77 cycles.

`mod` adds one digit because the remainder needs the last digit that the
quotient path can discard — 1, 2, 4, or 8 cycles depending on element width.

LA464 and LA664 use the same vector model and agree on every vector range:
29-61 for `.b`, 17-41 for `.h`, 11-31 for `.w`, 8-26 for `.d` for `div`;
the `mod` ranges are one digit higher (29-69, 17-45, 11-33, 8-27).

### Vector pseudocode

```text
vector_divmod_cycles(dividends, divisors, width, op):
    quotients = [trunc(|a| / |b|) for each lane]
    step = 64 // width
    active = min(count(q != 0 for q in quotients), step)
    if active == 0:
        L = 5 + step * 3
    else:
        span = max(bit_length(q) - ctz(q) for q in quotients if q != 0)
        n = floor(span / 4)
        L = 5 + step * 3 + active * (3 + n)
    if op == "mod":
        L += step * (1 if active else 0)
    return L
```

### Vector cycle ranges

For all lanes active:

| element | `step` | min (zero quotient) | `div` signed / unsigned | `mod` signed / unsigned |
| --- | ---: | ---: | ---: | ---: |
| `.d` (64-bit) | 1 | 8 | 26 / 27 | 27 / 28 |
| `.w` (32-bit) | 2 | 11 | 31 / 33 | 33 / 35 |
| `.h` (16-bit) | 4 | 17 | 41 / 45 | 45 / 49 |
| `.b` (8-bit) | 8 | 29 | 61 / 69 | 69 / 77 |

For partially active vectors, use the `active` term above. The measured
maximum-width values are:

```text
             1 lane   2 lanes  4 lanes  8 lanes  16 lanes
vdiv.bu        34       39       49       69        69
vdiv.hu        24       31       45       45        —
vdiv.wu        22       33       33       —         —
vdiv.du        27       27       —        —         —
```
