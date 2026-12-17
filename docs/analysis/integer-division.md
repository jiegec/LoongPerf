# Integer division and remainder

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

`quotient_bits` is the effective number of quotient bits after the divider
skips trailing zero pairs, not the raw bit length of the quotient:

```text
q = |dividend| / |divisor|          # magnitude quotient, q != 0
quotient_bits = bit_length(q) - 2 * floor(ctz(q) / 2)
```

Equivalently, it is the span from the highest to the lowest set bit of `q`,
plus one if the trailing-zero count is odd.  For example, `0x10 / 1` has
`bit_length=5`, `ctz=4`, so `quotient_bits=1` and latency 7; `0xf / 1` has
`bit_length=4`, `ctz=0`, so `quotient_bits=4` and latency 9; and `-2^63 / 1`
has `bit_length=64`, `ctz=63`, so `quotient_bits=2` and latency 8.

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

