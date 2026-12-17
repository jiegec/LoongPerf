---
hide:
  - navigation
---
# Analysis

What the measurements say about the LA664 and LA464 cores: the latency models
behind the instructions whose timing depends on their operands. How those
numbers are produced is on the [Methodology](../methodology.md) page.

The two cores share most of these models. Where they differ, the difference
is called out next to the numbers: the floating-point units and the vector
integer divider match on every recorded class, the scalar integer divider
differs only in how the remainder path terminates, and LA464 has no XOR zeroing
idiom (see [Zeroing idioms](zeroing-idioms.md)).

## Sections

- [Integer division and remainder](integer-division.md) — Scalar and vector div/mod ladders, idle-lane behavior, and cycle pseudocode.
- [Floating-point division, square root and reciprocal](floating-point-division.md) — Digit ladders, special classes, and per-unit cycle pseudocode.
- [Load latency](load-latency.md) — Scalar and vector load latencies and the LA664 forwarding exception.
- [Throughput of the variable-latency units](variable-latency-throughput.md) — Initiation intervals of the divider and transcendental units.
- [Zeroing idioms](zeroing-idioms.md) — XOR zeroing idiom and the move-elimination / ones-idiom checks.
- [Summary](summary.md) — Compact ranges and long-path costs across the models.
- [LA664 versus LA464](la664-vs-la464.md) — Insn-by-insn throughput and latency differences between the two cores.
