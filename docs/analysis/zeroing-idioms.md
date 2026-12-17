---
hide:
  - navigation
---
# Zeroing idioms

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

