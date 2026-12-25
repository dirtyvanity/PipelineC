# pyright: reportInvalidTypeForm=none
"""A write to part of a local that an earlier runtime `if` chose, inside a later
one, takes effect only on its path (#411).

if_branch_local_test.py assigns such locals whole. Here each hardware function
chooses `value` in an `if` or a ternary, then writes to part of it in the arms of
later statements: a struct field, an array element (constant, variable or loop
index), an element of a struct array, a bit or a slice of an integer, by `=`, an
augmented assignment or tuple targets, in an if/else, elif, nested `if`, match or
unrolled loop. `want` starts with the same choice, but is declared before the
`if`, and takes the same writes. (Where an arm annotates `value`, native
simulation needs it to write to a field of a struct.)

Registered in native_vs_vhdl_sim (pypeline_sim_debug.py, --comb): native
simulation and GHDL print the same values every cycle, and the sim_asserts hold
in both.
"""

from typing import NamedTuple

from pypeline import (
    MAIN,
    Reg,
    hw_func,
    sim_assert,
    sim_finish,
    sim_print,
    struct,
    uint1_t,
    uint2_t,
    uint5_t,
    uint8_t,
    uint32_t,
)


@struct
class pair_t(NamedTuple):
    x: uint8_t
    y: uint8_t[2]


@struct
class both_t(NamedTuple):
    value: uint32_t
    want: uint32_t


@hw_func
def pack(p: pair_t) -> uint32_t:
    return (uint32_t(p.x) << 16) | (uint32_t(p.y[0]) << 8) | p.y[1]


@hw_func
def write_struct(
    c0: uint1_t, c1: uint1_t, c2: uint1_t, a: uint8_t, b: uint8_t
) -> both_t:
    want: pair_t = pair_t(x=b, y=[a, 5])
    if c0:
        value: pair_t = pair_t(x=a, y=[b, a])
        want = pair_t(x=a, y=[b, a])
    else:
        value: pair_t = pair_t(x=b, y=[a, 5])
    if c1:
        value.y[0] = 9
        want.y[0] = 9
    elif c2:
        value.x = value.y[0]
        want.x = want.y[0]
    if c2:
        value.y[c1] += 1
        want.y[c1] += 1
    return both_t(value=pack(value), want=pack(want))


@hw_func
def write_constants(c0: uint1_t, c1: uint1_t, c2: uint1_t, a: uint8_t) -> both_t:
    want: pair_t = pair_t(x=4, y=[5, 6])
    if c0:
        value = pair_t(x=1, y=[2, 3])
        want = pair_t(x=1, y=[2, 3])
    else:
        value = pair_t(x=4, y=[5, 6])
    if c1:
        value.y[0] = value.x
        want.y[0] = want.x
    else:
        value.y[c2] = a
        want.y[c2] = a
    return both_t(value=pack(value), want=pack(want))


@hw_func
def write_or_replace(
    c0: uint1_t, c1: uint1_t, c2: uint1_t, a: uint8_t, b: uint8_t
) -> both_t:
    want: pair_t = pair_t(x=b, y=[a, 2])
    if c0:
        value: pair_t = pair_t(x=a, y=[b, 1])
        want = pair_t(x=a, y=[b, 1])
    else:
        value: pair_t = pair_t(x=b, y=[a, 2])
    if c1:
        value.y[0] = 1
        want.y[0] = 1
    else:
        value = pair_t(x=b, y=[a, 2])
        want = pair_t(x=b, y=[a, 2])
    # Read, then written, in one arm and replaced, then written, in the other
    if c2:
        value.x = value.x + value.y[0]
        want.x = want.x + want.y[0]
    else:
        value = pair_t(x=a, y=[b, 1])
        value.y[1] = 7
        want = pair_t(x=a, y=[b, 1])
        want.y[1] = 7
    return both_t(value=pack(value), want=pack(want))


@hw_func
def write_nested(
    c0: uint1_t, c1: uint1_t, c2: uint1_t, a: uint8_t, b: uint8_t
) -> both_t:
    want: pair_t = pair_t(x=b, y=[a, 5])
    if c0:
        value: pair_t = pair_t(x=a, y=[b, a])
        want = pair_t(x=a, y=[b, a])
    else:
        value: pair_t = pair_t(x=b, y=[a, 5])
    if c1:
        if c2:
            value.x = 1
            want.x = 1
        else:
            value.y[0], value.y[1] = value.y[1], value.x
            want.y[0], want.y[1] = want.y[1], want.x
    return both_t(value=pack(value), want=pack(want))


@hw_func
def write_match(c0: uint1_t, sel: uint2_t, a: uint8_t, b: uint8_t) -> both_t:
    want: pair_t = pair_t(x=b, y=[a, 5])
    if c0:
        value: pair_t = pair_t(x=a, y=[b, a])
        want = pair_t(x=a, y=[b, a])
    else:
        value: pair_t = pair_t(x=b, y=[a, 5])
    match sel:
        case 0:
            value.x = 1
            want.x = 1
        case 1 | 2:
            value.y[sel[1]] = 2
            want.y[sel[1]] = 2
    return both_t(value=pack(value), want=pack(want))


@hw_func
def write_loop(
    c0: uint1_t, bits: uint1_t[2], a: uint8_t, b: uint8_t[2], c: uint8_t[2]
) -> both_t:
    want: uint8_t[2] = c
    if c0:
        value = b
        want = b
    else:
        value = c
    for i in range(2):
        if bits[i]:
            value[i] = a + i
            want[i] = a + i
    return both_t(
        value=(uint32_t(value[0]) << 8) | value[1],
        want=(uint32_t(want[0]) << 8) | want[1],
    )


@hw_func
def write_struct_array(
    c0: uint1_t, c1: uint1_t, c2: uint1_t, a: pair_t[2], b: pair_t[2]
) -> both_t:
    want: pair_t[2] = b
    if c0:
        value = a
        want = a
    else:
        value = b
    if c1:
        value[c2].y[1] = 77
        want[c2].y[1] = 77
    else:
        value[1] = a[0]
        want[1] = a[0]
    return both_t(
        value=pack(value[0]) ^ (pack(value[1]) << 4),
        want=pack(want[0]) ^ (pack(want[1]) << 4),
    )


@hw_func
def write_bits(c0: uint1_t, c1: uint1_t, c2: uint1_t, a: uint8_t, b: uint8_t) -> both_t:
    value = a if c0 else b
    want: uint8_t = a if c0 else b
    if c1:
        value[7:4] = b[3:0]
        want[7:4] = b[3:0]
    else:
        value[0] = c2
        want[0] = c2
    if c2:
        value ^= 3
        want ^= 3
    return both_t(value=value, want=want)


@MAIN
def top():
    count: Reg[uint5_t]
    c0 = count[0]
    c1 = count[1]
    c2 = count[2]
    sel: uint2_t = count[2:1]
    a: uint8_t = (count * 37) + 11
    b: uint8_t = (count * 59) + 130
    bits: uint1_t[2]
    bits[0] = c1
    bits[1] = c2
    bytes_a: uint8_t[2]
    bytes_a[0] = a
    bytes_a[1] = b
    bytes_b: uint8_t[2]
    bytes_b[0] = b
    bytes_b[1] = 1
    pairs_a: pair_t[2]
    pairs_a[0] = pair_t(x=a, y=[b, 3])
    pairs_a[1] = pair_t(x=b, y=[4, a])
    pairs_b: pair_t[2]
    pairs_b[0] = pair_t(x=5, y=[a, b])
    pairs_b[1] = pair_t(x=a, y=[6, b])

    in_struct = write_struct(c0, c1, c2, a, b)
    constants = write_constants(c0, c1, c2, a)
    replaced = write_or_replace(c0, c1, c2, a, b)
    nested = write_nested(c0, c1, c2, a, b)
    in_match = write_match(c0, sel, a, b)
    in_loop = write_loop(c0, bits, a, bytes_a, bytes_b)
    in_structs = write_struct_array(c0, c1, c2, pairs_a, pairs_b)
    in_bits = write_bits(c0, c1, c2, a, b)

    sim_print(
        f"count={count} struct={in_struct.value} constants={constants.value} "
        f"replaced={replaced.value} nested={nested.value} match={in_match.value} "
        f"loop={in_loop.value} structs={in_structs.value} bits={in_bits.value}",
        debug=True,
    )
    sim_assert(in_struct.value == in_struct.want, "field and element")
    sim_assert(constants.value == constants.want, "constant structs")
    sim_assert(replaced.value == replaced.want, "replaced in the other arm")
    sim_assert(nested.value == nested.want, "if inside an arm")
    sim_assert(in_match.value == in_match.want, "match")
    sim_assert(in_loop.value == in_loop.want, "unrolled loop")
    sim_assert(in_structs.value == in_structs.want, "array of structs")
    sim_assert(in_bits.value == in_bits.want, "bits of an integer")
    if count == 31:
        sim_finish()
    count += 1
