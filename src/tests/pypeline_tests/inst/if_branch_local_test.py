# pyright: reportInvalidTypeForm=none
"""A local first assigned inside a runtime `if` is a mux after it (#411).

Elaboration builds the mux when the local is read
(PY_TO_LOGIC.FuncElaborator._join_locals and _resolve_join); before the fix it
stopped with "Unknown name 'value'". Native simulation runs the statements as
Python. top gives every combination of three condition bits to hardware
functions that choose a value in each form:

- an if/else, a ternary, which lowers to the same `if`, and an annotated
  assignment in each arm;
- an elif chain, an `if` inside an arm, a match, and an `if` that keeps the
  value an earlier one chose;
- a hardware value in one arm and a constant in the other;
- a constant, plain or with a type, that one arm of a later `if` replaces with a
  hardware value, and one that both arms, an elif chain, a match, a ternary or
  an `if` in an unrolled loop replaces;
- values of several types: a signed and a one-bit integer, a struct (built from
  hardware and from constants), arrays of each, and an enum;
- a tuple swap, a hardware loop index, an unrolled loop that keeps the last hit,
  and an augmented assignment;
- a value read inside an arm and assigned again there;
- a value and a string that a simulation-only call logs.

Every choice is checked against a local declared before the `if`. Registered in
native_vs_vhdl_sim (pypeline_sim_debug.py, --comb): native simulation and GHDL
print the same values every cycle, and the sim_asserts hold in both.
if_branch_const_test.py has the locals whose arms are all constants, and
if_branch_local_error_test.py the forms that stay errors.
"""

from enum import IntEnum
from typing import NamedTuple

from pypeline import (
    MAIN,
    Reg,
    enum,
    hw_func,
    int9_t,
    sim_assert,
    sim_finish,
    sim_output,
    sim_print,
    struct,
    uint1_t,
    uint2_t,
    uint4_t,
    uint8_t,
    uint16_t,
)


@enum
class state_t(IntEnum):
    IDLE = 0
    RUN = 1
    DONE = 2


@struct
class pair_t(NamedTuple):
    x: uint16_t
    y: uint8_t[2]


@hw_func
def choose_if(sel: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    if sel:
        value = a
    else:
        value = b
    return value


@hw_func
def choose_ternary(sel: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    value = a if sel else b
    return value


@hw_func
def choose_annotated(sel: uint1_t, a: uint8_t, b: uint8_t) -> uint16_t:
    if sel:
        value: uint16_t = a
    else:
        value: uint16_t = b
    return value


@hw_func
def choose_elif(c0: uint1_t, c1: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    if c0:
        value = a
    elif c1:
        value = 200
    else:
        value = b
    return value


@hw_func
def choose_nested(c0: uint1_t, c1: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    if c0:
        if c1:
            value = a
        else:
            value = 7
    else:
        value = b
    return value


@hw_func
def choose_match(sel: uint2_t, a: uint8_t, b: uint8_t) -> uint8_t:
    match sel:
        case 0:
            value = a
        case 1 | 2:
            value = b
        case _:
            value = 9
    return value


@hw_func
def choose_kept(c0: uint1_t, c1: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    if c0:
        value = a
    else:
        value = 1
    if c1:
        value = b
    return value


@hw_func
def choose_signed(sel: uint1_t, a: uint8_t) -> int9_t:
    n: int9_t = a
    negated: int9_t = -n
    value = negated if sel else n
    return value


@hw_func
def choose_bit(sel: uint1_t, a: uint8_t) -> uint1_t:
    if sel:
        value = a[0]
    else:
        value = a[1]
    return value


@hw_func
def choose_struct(c0: uint1_t, c1: uint1_t, a: uint8_t, b: uint8_t) -> pair_t:
    if c0:
        value = pair_t(x=300, y=[2, 3])
    else:
        value = pair_t(x=a, y=[b, a])
    if c1:
        value = pair_t(x=77, y=value.y)
    return value


@hw_func
def choose_struct_const(sel: uint1_t) -> pair_t:
    value = pair_t(300, (2, 3)) if sel else pair_t(4, (5, 6))
    return value


@hw_func
def choose_array(sel: uint1_t, i: uint1_t, a: pair_t, b: pair_t) -> uint8_t:
    if sel:
        value = a.y
    else:
        value = b.y
    index = i if sel else 0
    return value[index]


@hw_func
def choose_struct_array(sel: uint1_t, a: pair_t, b: pair_t) -> uint16_t:
    pairs: pair_t[2]
    pairs[0] = a
    pairs[1] = b
    swapped: pair_t[2]
    swapped[0] = b
    swapped[1] = a
    if sel:
        value = pairs
    else:
        value = swapped
    return value[1].x


@hw_func
def choose_enum(c0: uint1_t, c1: uint1_t, now: state_t) -> state_t:
    value = state_t.RUN if c0 else state_t.DONE
    if c1:
        value = now
    return value


@hw_func
def choose_swap(sel: uint1_t, a: uint8_t, b: uint8_t) -> uint16_t:
    if sel:
        hi, lo = a, b
    else:
        hi, lo = b, a
    return (hi << 8) | lo


@hw_func
def last_hit(bits: uint1_t[4], values: uint8_t[4], none: uint8_t) -> uint8_t:
    hit = none
    for i in range(4):
        # Assigned in one arm only, but read only there
        if bits[i]:
            candidate = values[i]
            hit = candidate
    return hit


@hw_func
def choose_augmented(sel: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    value = a if sel else b
    value ^= 0x5A
    if sel:
        next_value = value
        value = 3
    else:
        next_value = 0
    return value ^ next_value


@hw_func
def replace_const(sel: uint1_t, a: uint8_t) -> uint8_t:
    # Before the fix `value` stayed 0 in hardware, without an error
    value = 0
    if sel:
        value = a + 7
    return value


@hw_func
def replace_typed_const(sel: uint2_t, a: uint8_t) -> uint8_t:
    value = uint8_t(0)
    if sel == 3:
        value = triple(a)
    return value


@hw_func
def replace_const_forms(low: uint2_t, a: uint8_t, b: uint8_t) -> uint8_t[5]:
    both = 0
    if low[0]:
        both = a
    else:
        both = b
    chain = 1
    if low == 1:
        chain = a
    elif low == 2:
        chain = b
    matched = 2
    match low:
        case 1:
            matched = a
        case 3:
            matched = b
    ternary = 3
    ternary = a if low[1] else ternary
    looped = 4
    for i in range(4):
        if low == i:
            looped = a ^ i
    results: uint8_t[5]
    results[0] = both
    results[1] = chain
    results[2] = matched
    results[3] = ternary
    results[4] = looped
    return results


@hw_func
def triple(a: uint8_t) -> uint8_t:
    return a * 3


@sim_output
def log_choice(what, value):
    pass


@hw_func
def choose_logged(sel: uint1_t, a: uint8_t, b: uint8_t) -> uint8_t:
    what = "first" if sel else "other"
    value = a if sel else b
    log_choice(what, value)
    return value


@MAIN
def top():
    count: Reg[uint4_t]
    c0 = count[0]
    c1 = count[1]
    a: uint8_t = (count * 37) + 11
    b: uint8_t = (count * 59) + 130
    pair_a: pair_t
    pair_a.x = a
    pair_a.y[0] = a
    pair_a.y[1] = b
    pair_b: pair_t
    pair_b.x = b
    pair_b.y[0] = b
    pair_b.y[1] = 1

    # What each function returns, through locals declared before the `if`
    first: uint8_t = b
    elif_want: uint8_t = b
    nested_want: uint8_t = b
    signed_want: int9_t = a
    bit_want: uint1_t = a[1]
    swap_want: uint16_t = (b << 8) | a
    struct_x: uint16_t = a
    struct_y0: uint8_t = b
    const_x: uint16_t = 4
    array_want: uint8_t = b
    array_x_want: uint16_t = a
    enum_want: state_t = state_t.DONE
    augmented_want: uint8_t = b ^ 0x5A
    if c0:
        first = a
        elif_want = a
        nested_want = 7
        signed_want = -signed_want
        bit_want = a[0]
        swap_want = (a << 8) | b
        struct_x = 300
        struct_y0 = 2
        const_x = 300
        array_want = pair_a.y[c1]
        array_x_want = b
        enum_want = state_t.RUN
        augmented_want = a ^ 0x5A ^ 3
    kept_want: uint8_t = 1
    if c0:
        kept_want = a
    if c1:
        kept_want = b
        struct_x = 77
        enum_want = state_t.IDLE
        if c0:
            nested_want = a
        else:
            elif_want = 200
    low: uint2_t = count
    match_want: uint8_t = b
    if low == 0:
        match_want = a
    if low == 3:
        match_want = 9
    bits: uint1_t[4]
    values: uint8_t[4]
    hit_want: uint8_t = 250
    for i in range(4):
        bits[i] = count[i]
        values[i] = a + i
        if count[i]:
            hit_want = a + i

    replaced_want: uint8_t = 0
    if c0:
        replaced_want = a + 7
    typed_want: uint8_t = 0
    if low == 3:
        typed_want = a * 3
    forms_want: uint8_t[5]
    forms_want[0] = b
    forms_want[1] = 1
    forms_want[2] = 2
    forms_want[3] = 3
    forms_want[4] = a ^ low
    if c0:
        forms_want[0] = a
    if c1:
        forms_want[3] = a
    if low == 1:
        forms_want[1] = a
        forms_want[2] = a
    if low == 2:
        forms_want[1] = b
    if low == 3:
        forms_want[2] = b

    by_if = choose_if(c0, a, b)
    by_ternary = choose_ternary(c0, a, b)
    by_annotated = choose_annotated(c0, a, b)
    by_elif = choose_elif(c0, c1, a, b)
    by_nested = choose_nested(c0, c1, a, b)
    by_match = choose_match(low, a, b)
    kept = choose_kept(c0, c1, a, b)
    signed = choose_signed(c0, a)
    bit = choose_bit(c0, a)
    pair = choose_struct(c0, c1, a, b)
    const_pair = choose_struct_const(c0)
    element = choose_array(c0, c1, pair_a, pair_b)
    pair_x = choose_struct_array(c0, pair_a, pair_b)
    state = choose_enum(c0, c1, state_t.IDLE)
    swapped = choose_swap(c0, a, b)
    hit = last_hit(bits, values, 250)
    augmented = choose_augmented(c0, a, b)
    logged = choose_logged(c0, a, b)
    replaced = replace_const(c0, a)
    typed = replace_typed_const(low, a)
    forms = replace_const_forms(low, a, b)
    state_ok: uint1_t = state == enum_want

    sim_print(
        f"count={count} if={by_if} ternary={by_ternary} annotated={by_annotated} "
        f"elif={by_elif} nested={by_nested} match={by_match} kept={kept} "
        f"signed={signed} bit={bit} pair={pair.x},{pair.y[0]},{pair.y[1]} "
        f"const_pair={const_pair.x},{const_pair.y[0]},{const_pair.y[1]} "
        f"element={element} pair_x={pair_x} state_ok={state_ok} swapped={swapped} "
        f"hit={hit} augmented={augmented} logged={logged} "
        f"replaced={replaced} typed={typed} both={forms[0]} chain={forms[1]} "
        f"matched={forms[2]} ternary_const={forms[3]} looped={forms[4]}",
        debug=True,
    )
    sim_assert(by_if == first, "if/else")
    sim_assert(by_ternary == first, "ternary")
    sim_assert(by_annotated == first, "annotated in each arm")
    sim_assert(by_elif == elif_want, "elif chain")
    sim_assert(by_nested == nested_want, "if inside an arm")
    sim_assert(by_match == match_want, "match")
    sim_assert(kept == kept_want, "value kept from an earlier if")
    sim_assert(signed == signed_want, "signed")
    sim_assert(bit == bit_want, "one bit")
    sim_assert(pair.x == struct_x, "struct field")
    sim_assert(pair.y[0] == struct_y0, "struct array field")
    sim_assert(const_pair.x == const_x, "constant structs")
    sim_assert(element == array_want, "array")
    sim_assert(pair_x == array_x_want, "array of structs")
    sim_assert(state_ok, "enum")
    sim_assert(swapped == swap_want, "tuple targets")
    sim_assert(hit == hit_want, "unrolled loop")
    sim_assert(augmented == augmented_want, "augmented assignment")
    sim_assert(logged == first, "passed to a simulation-only call")
    sim_assert(replaced == replaced_want, "constant replaced in one arm")
    sim_assert(typed == typed_want, "typed constant replaced in one arm")
    for i in range(5):
        sim_assert(forms[i] == forms_want[i], "constant replaced in each form")
    if count == 15:
        sim_finish()
    count += 1
