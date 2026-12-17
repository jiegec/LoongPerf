---
hide:
  - navigation
---
# Load latency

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
`0xa8` (see the [Methodology](../methodology.md) page), but the latency data was
taken with aligned buffers, so unaligned latency is unmeasured rather than
measured-and-equal.

