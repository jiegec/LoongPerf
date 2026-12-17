---
hide:
  - navigation
---
# Floating-point division, square root and reciprocal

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

