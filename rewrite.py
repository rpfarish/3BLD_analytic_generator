"""
What letters to drill for edges and corners
Easier to go through edge example first.
Identify how long to make the cycle: let's just say 3 for now
Then pick pairs to fill the slots

Put pairs onto a blank 9 x 6 cube state
Translate cube into kociemba cube string
Generate scram
...
Profit.
"""

import sys
from collections import defaultdict
from enum import IntEnum
from random import choice, shuffle

import kociemba
from dlin.tracer import rotate_to_buffer
from Settings.settings import Settings
from Ui.interface import CLIInterface

ui = CLIInterface()

settings = Settings(ui)


def select_cycles(
    categorize_cycles: dict[tuple[str, str], list[str]],
    max_cycle_len: int = 3,
) -> list[str]:
    keys = list(categorize_cycles.keys())
    shuffle(keys)  # randomness lives here

    used = set()
    cycles = []
    for a, b in keys:
        if len(cycles) >= max_cycle_len:
            break
        if a not in used and b not in used:
            cycles.append(choice(categorize_cycles[(a, b)]))
            used.add(a)
            used.add(b)

    return cycles


algs = ["UBLD", "RUFD", "BUDL", "DFUR"]
# algs = [algs[0]]
categorize_cycles: dict[tuple[str, str], list[str]] = defaultdict(list)
buffer_weight = {buf: i for i, buf in enumerate(settings.dlin_buffers["edge"])}

buff = settings.dlin_buffers["corner"]
if not algs:
    sys.exit(0)

m = len(algs[-1])
first = slice(m // 2)
second = slice(m // 2, None)

for pair in algs:
    a, b = pair[first], pair[second]
    ra, rb = rotate_to_buffer(a, buff), rotate_to_buffer(b, buff)
    x, y = sorted([ra, rb], key=lambda x: buffer_weight[x])
    categorize_cycles[(x, y)].append(a + b)

cycles = select_cycles(categorize_cycles, 3)
print(cycles)


def is_edge_ori(pair: str) -> bool:
    if pair.startswith(("U", "D")):
        return True

    return pair.startswith(("F", "B")) and not pair.endswith(("U", "D"))


edge_ori = [0] * 12
edge_perm = list(range(12))
# INFO: Order goes from UB clockwise then DF clockwise then FR clockwise


class CubeNamedState(IntEnum):
    UB = 0
    BU = 0
    UR = 1
    RU = 1
    UF = 2
    FU = 2
    UL = 3
    LU = 3
    DF = 4
    FD = 4
    DR = 5
    RD = 5
    DB = 6
    BD = 6
    DL = 7
    LD = 7
    FR = 8
    RF = 8
    FL = 9
    LF = 9
    BL = 10
    LB = 10
    BR = 11
    RB = 11


"""
Should edge be oriented?
If first pair in cycle then normally yes

What about second and onward?
Well the second pair loc needs to be oriented in a way such that you preseve the cycle
EG you had CA then UB needs to have the next edge.
But should that edge be flipped or not?
Well if the next pair was BE then no UB should have oriented edge
So 0 + 0 = 0
What about CA MD?
0 + 1 = 1
So UB here should be unoriented.


What about if you had BU as a target?
CZ BE
1 + 0  = 1

CZ MD
1 + 1 = 0 mod 2

This confirms what I had thought.


CZ MD

Track if the sticker is oriented not just the piece itself???
UF C: 0 n/a ori 0 = 0
DF Z: 1 prev C ori 0 = 1
UB M: 1 prev Z ori 1 = 0
UR
UL

sticker: where it needs to go
C: UF
DF:

like if the target sticker is diff than the ori version of the sticker then
it needs flipped

target location != oriented version + if target sticker is not ori
0+0 = 0
0+1 = 1
1+1 = 0
1+0 = 1
0+0 = 0


no I think it's like this
is source ori == dest ori and if location it's going is diff from oriented version
then invert it
"""

# TODO: switch this to be settings buffer
cur_loc = "UF"
cycles_flat = []


m = len(cycles[-1])
first = slice(m // 2)
second = slice(m // 2, None)


for pair in cycles:
    a, b = pair[first], pair[second]
    cycles_flat.extend((a, b))

cycles_flat.append(cur_loc)

print(cycles_flat)

# edge_ori = [0] * 12
# edge_perm = list(range(12))


KOCIEMBA_ORDER = "URFDLB"


FACE_BASE = {"U": 0, "R": 9, "F": 18, "D": 27, "L": 36, "B": 45}

CORNER_SLOTS = ["URF", "UFL", "ULB", "UBR", "DFR", "DLF", "DBL", "DRB"]
CORNER_FACELETS = {
    "URF": (8, 9, 20),
    "UFL": (6, 18, 38),
    "ULB": (0, 36, 47),
    "UBR": (2, 45, 11),
    "DFR": (29, 26, 15),
    "DLF": (27, 44, 24),
    "DBL": (33, 53, 42),
    "DRB": (35, 17, 51),
}
CORNER_COLORS = {name: tuple(name) for name in CORNER_SLOTS}

EDGE_SLOTS = ["UB", "UR", "UF", "UL", "DF", "DR", "DB", "DL", "FR", "FL", "BL", "BR"]
EDGE_INDICES = {i: edge for i, edge in enumerate(EDGE_SLOTS)}
EDGE_FACELETS = {
    "UR": (5, 10),
    "UF": (7, 19),
    "UL": (3, 37),
    "UB": (1, 46),
    "DR": (32, 16),
    "DF": (28, 25),
    "DL": (30, 43),
    "DB": (34, 52),
    "FR": (23, 12),
    "FL": (21, 41),
    "BL": (50, 39),
    "BR": (48, 14),
}
EDGE_COLORS = {name: tuple(name) for name in EDGE_SLOTS}

SOLVED_FACELETS = "UUUUUUUUURRRRRRRRRFFFFFFFFFDDDDDDDDDLLLLLLLLLBBBBBBBBB"


def make_cubestring(edge_ori, edge_perm) -> str:
    state = list(SOLVED_FACELETS)

    for i, target_edge in enumerate(EDGE_SLOTS):
        ori = edge_ori[i]
        perm = edge_perm[i]

        c1, c2 = EDGE_COLORS[EDGE_INDICES[perm]]

        if ori:
            c1, c2 = c2, c1

        a, b = EDGE_FACELETS[target_edge]

        state[a] = c1
        state[b] = c2

    return "".join(state)


def is_not_oriented(dest: bool, sticker: bool) -> int:
    return int(dest != sticker)


print(edge_ori, edge_perm)
# NOTE: target location != oriented version + if target sticker is not ori
for sticker in cycles_flat:
    # print(sticker)
    # i = CubeNamedState[cur_loc].value
    # j = CubeNamedState[sticker].value
    # print("index", i, j)
    #
    # new_ori = is_edge_ori(sticker) != is_edge_ori(cur_loc)
    # new_ori = int(
    #     not new_ori
    #     if is_edge_ori(cur_loc) == rotate_to_buffer(cur_loc, buff)
    #     else new_ori
    # )
    #
    # edge_ori[i] = new_ori
    #
    # print(is_edge_ori(cur_loc), rotate_to_buffer(cur_loc, buff), is_edge_ori(sticker))
    # edge_perm[i] = j
    # cur_loc = sticker
    # print("cur loc", cur_loc)

    # is the sticker on the piece where we are putting the target sticker oriented?
    dest_ori = is_edge_ori(cur_loc)
    sticker_ori = is_edge_ori(sticker)
    print("DEST", cur_loc, dest_ori, "STICKER", sticker, sticker_ori)
    new_sticker_ori = is_not_oriented(dest_ori, sticker_ori)
    print("NEW STICKER ORI", new_sticker_ori)

    i = CubeNamedState[cur_loc].value
    edge_ori[i] = new_sticker_ori

    j = CubeNamedState[sticker].value
    edge_perm[i] = j

    cur_loc = sticker

print(edge_ori, edge_perm)

facelets = make_cubestring(edge_ori, edge_perm)
max_depth = 24
scram = kociemba.solve(SOLVED_FACELETS, facelets, max_depth=max_depth)
print(scram)
