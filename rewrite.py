import random
from collections import defaultdict
from enum import IntEnum
from math import exp

import kociemba
from Commands.commands import select_cycles
from dlin.tracer import rotate_to_buffer
from Settings.settings import Settings
from Ui.interface import CLIInterface

ui = CLIInterface()
settings = Settings(ui)


KOCIEMBA_ORDER = "URFDLB"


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

    for i, target in enumerate(EDGE_SLOTS):
        c1, c2 = EDGE_COLORS[EDGE_INDICES[edge_perm[i]]]
        a, b = EDGE_FACELETS[target]

        state[a], state[b] = (c2, c1) if edge_ori[i] else (c1, c2)

    return "".join(state)


def is_not_oriented(dest: bool, sticker: bool) -> int:
    return int(dest != sticker)


def sample_first_cycle_length(
    num_cubies: int,
    required_pair_count: int,
    rng=random,
) -> int:
    """
    Sample a cycle length (excluding the buffer) from a bell curve over
    [0, num_cubies - 1], truncated to lengths >= 2 * required_pair_count.
    """
    low = 2 * required_pair_count
    high = num_cubies - 1

    if num_cubies < 2 or required_pair_count < 0 or low > high:
        raise ValueError("Invalid num_cubies / required_pair_count")

    mean = high / 2
    std_dev = high / 4

    lengths = range(low, high + 1)
    weights = [exp(-0.5 * ((n - mean) / std_dev) ** 2) for n in lengths]
    return rng.choices(lengths, weights)[0]


algs = ["UBLD", "RUFD", "BUDL", "DFUR"]
algs = [
    "RFBD",
    "DLBD",
    "UBLF",
    "ULDB",
    "BUDF",
    "FDRB",
    "LDUL",
    "FLBD",
    "RFBR",
    "RFLB",
    "RBFL",
    "URRF",
    "DRRU",
    "DFBU",
    "LDLU",
    "FRBU",
    "RFDR",
    "LBRD",
    "LULB",
    "RUUL",
    "LBUB",
    "BDLB",
    "LUBD",
    "DBLF",
    "RURF",
    "LDBD",
    "UBBR",
    "LBFR",
    "UBRB",
    "DRUB",
    "LDLF",
    "LUBU",
    "LURB",
    "DRLU",
    "RBRD",
    "UBFL",
    "RDBR",
    "RDRU",
    "LBDF",
    "DLRD",
    "FLBL",
    "FRLB",
    "DBUR",
    "FRDB",
    "LFBL",
    "LFFR",
    "BDUR",
    "RFUR",
    "DRFD",
    "FRBL",
    "DBDR",
    "RBDF",
    "DFBL",
    "BDFD",
    "BRBD",
    "DBFL",
    "BLUL",
    "FDBU",
    "DLFR",
    "BUBD",
    "UBLB",
    "URUB",
    "RDBD",
    "BLFR",
    "DBLU",
    "LFRB",
    "ULLD",
    "RUDR",
    "RBLU",
    "RFRD",
    "DRUL",
    "RFUB",
    "LFDL",
    "FDDB",
    "BLFL",
    "RDLB",
    "RBUL",
    "LFDR",
    "RURD",
    "ULRF",
    "FDBL",
    "BLUR",
    "BLBR",
    "FLDR",
]

categorize_cycles: dict[tuple[str, str], list[str]] = defaultdict(list)
buffer_weight = {buf: i for i, buf in enumerate(settings.dlin_buffers["edge"])}

buff = settings.dlin_buffers["corner"]

m = len(algs[-1])
first, second = slice(m // 2), slice(m // 2, None)

for pair in algs:
    a, b = pair[first], pair[second]
    ra, rb = rotate_to_buffer(a, buff), rotate_to_buffer(b, buff)
    x, y = sorted([ra, rb], key=lambda x: buffer_weight[x])
    categorize_cycles[(x, y)].append(a + b)

required_pair_count = 3
cycles = select_cycles(categorize_cycles, required_pair_count)
print(cycles)


def is_edge_ori(pair: str) -> bool:
    return pair[0] in "UD" or pair[0] in "FB" and pair[1] not in "UD"


edge_ori = [0] * 12
edge_perm = list(range(12))


class CubeNamedState(IntEnum):
    UB = BU = 0
    UR = RU = 1
    UF = FU = 2
    UL = LU = 3
    DF = FD = 4
    DR = RD = 5
    DB = BD = 6
    DL = LD = 7
    FR = RF = 8
    FL = LF = 9
    BL = LB = 10
    BR = RB = 11


# TODO: switch this to be settings buffer
cur_loc = "UF"
cycles_flat = []

m = len(cycles[-1])
first, second = slice(m // 2), slice(m // 2, None)

for pair in cycles:
    a, b = pair[first], pair[second]
    cycles_flat.extend((a, b))


print(edge_ori, edge_perm)
remaining_edge_slots = set(EDGE_SLOTS)
remaining_edge_slots.discard(rotate_to_buffer(cur_loc, buff))

# make cycle len even
first_cycle_len = sample_first_cycle_length(12, required_pair_count)
first_cycle_len -= first_cycle_len % 2

placeholders = [None] * ((first_cycle_len - len(cycles_flat)) // 2)
print(first_cycle_len)
print(cycles_flat)
print(placeholders)

combined_cycles: list[str | None] = cycles + placeholders
random.shuffle(combined_cycles)
print("combined_cycles", combined_cycles)

combined_cycles_flat = []
m = len(cycles[-1])
first, second = slice(m // 2), slice(m // 2, None)

for pair in combined_cycles:
    if pair is None:
        a, b = None, None
    else:
        a, b = pair[first], pair[second]

    print("A", a, "B", b)
    combined_cycles_flat.extend((a, b))

combined_cycles_flat.append(cur_loc)
print("combined_cycles_flat", combined_cycles_flat)


for p in cycles_flat:
    remaining_edge_slots.discard(rotate_to_buffer(p, buff))

print("before loop", remaining_edge_slots)

for sticker in combined_cycles_flat:
    if sticker is None:
        sticker = random.choice(tuple(remaining_edge_slots))
        remaining_edge_slots.discard(sticker)
        inv = random.choice((-1, 1))
        sticker: str = sticker[::inv]
        print("sticker", type(sticker), sticker)

    i = CubeNamedState[cur_loc].value
    j = CubeNamedState[sticker].value

    # Get ori for edge after it gets placed (0 is oriented)
    edge_ori[i] = is_not_oriented(is_edge_ori(cur_loc), is_edge_ori(sticker))
    edge_perm[i] = j

    cur_loc = sticker


# Pick cycles but the target cycles can't all be together at the start That'd be :(
# for sticker in cycles_flat:
#     i = CubeNamedState[cur_loc].value
#     j = CubeNamedState[sticker].value
#
#     # Get ori for edge after it gets placed (0 is oriented)
#     edge_ori[i] = is_not_oriented(is_edge_ori(cur_loc), is_edge_ori(sticker))
#     edge_perm[i] = j
#
#     remaining_edge_slots.discard(rotate_to_buffer(cur_loc, buff))
#     cur_loc = sticker
#

print(edge_ori, edge_perm)
print(remaining_edge_slots)


def random_layout(pieces, positions, sides):
    open_pos = list(positions)
    open_pcs = list(pieces)
    placement = {}
    while open_pos:
        p = open_pos.pop(random.randrange(len(open_pos)))
        c = open_pcs.pop(random.randrange(len(open_pcs)))
        placement[p] = (c, random.randrange(sides))
    return placement


# NOTE: we first decide "main" cycle then randomly pick the rest
# This won't work for when we start doing it for floating tho
# We will need to start using the buffer order to keep prebuffers normalize

facelets = make_cubestring(edge_ori, edge_perm)
max_depth = 24
scram = kociemba.solve(SOLVED_FACELETS, facelets, max_depth=max_depth)
print(scram)
