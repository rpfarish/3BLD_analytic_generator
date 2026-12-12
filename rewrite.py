import random
from collections import defaultdict
from enum import IntEnum
from math import exp
from typing import Literal, NamedTuple

from dlin.tracer import rotate_to_buffer
from Letterscheme.letterscheme import (
    LetterScheme,
    convert_letterpairs,
    sort_face_precedence,
)
from rewrite_cubestring import solve_state
from Settings.settings import Settings
from Ui.interface import CLIInterface

ui = CLIInterface()
settings = Settings(ui)
combined_edge_cycles_flat = []
edge_cycles_flat = []


type PieceType = Literal["edge", "corner"]


class Pair(NamedTuple):
    first: str
    second: str


class CubeEdges(IntEnum):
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


class CubeCorners(IntEnum):
    UBL = BUL = LUB = 0
    UBR = RUB = BUR = 1
    UFR = FUR = RUF = 2
    UFL = LUF = FUL = 3
    DFL = FDL = LDF = 4
    DFR = RDF = FDR = 5
    DBR = BDR = RDB = 6
    DBL = LDB = BDL = 7


CORNER_FACELET_ORDER = {
    "UBL": -1,
    "UBR": 1,
    "UFR": -1,
    "UFL": 1,
    "DFL": -1,
    "DFR": 1,
    "DBR": -1,
    "DBL": 1,
}


CORNER_ORI = {
    "UBL": 0,
    "UBR": 0,
    "UFR": 0,
    "UFL": 0,
    "LUB": 1,
    "LUF": 2,
    "LDF": 1,
    "LDB": 2,
    "FUL": 1,
    "FUR": 2,
    "FDR": 1,
    "FDL": 2,
    "RUF": 1,
    "RUB": 2,
    "RDB": 1,
    "RDF": 2,
    "BUR": 1,
    "BUL": 2,
    "BDL": 1,
    "BDR": 2,
    "DFL": 0,
    "DFR": 0,
    "DBR": 0,
    "DBL": 0,
}


def check_valid_perm(state):
    state = list(state)

    res = 0
    print(state)
    c = 0
    while c < len(state):
        cur = state[c]
        if c == cur:
            c += 1
            continue

        target = state[c]
        state[c], state[target] = state[target], state[c]
        res += 1

    return res % 2 == 0


def select_cycles(
    categorize_cycles: dict[Pair, list[Pair]],
    max_cycle_len: int = 3,
) -> list[Pair]:
    keys = list(categorize_cycles.keys())
    random.shuffle(keys)

    used = set()
    cycles = []
    for a, b in keys:
        if len(cycles) >= max_cycle_len:
            break
        if a not in used and b not in used:
            cycles.append(random.choice(categorize_cycles[Pair(a, b)]))
            used.add(a)
            used.add(b)

    return cycles


def is_edge_ori(pair: str) -> bool:
    return pair[0] in "UD" or pair[0] in "FB" and pair[1] not in "UD"


def is_corner_ori(pair: str) -> bool:
    return pair[0] in "UD"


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


def get_random_layout(pieces, cur_ori_parity, cur_perm_parity, sides):
    pieces = list(pieces)
    n = len(pieces)

    cubies = pieces[:]
    parity = 0
    for i in range(n - 1, 0, -1):
        j = random.randint(0, i)
        if i != j:
            cubies[i], cubies[j] = cubies[j], cubies[i]
            parity ^= 1

    if (cur_perm_parity + parity) % 2:
        cubies[0], cubies[1] = cubies[1], cubies[0]

    orientations = [random.randrange(sides) for _ in range(n - 1)]
    orientations.append((-cur_ori_parity - sum(orientations)) % sides)

    return dict(zip(pieces, zip(cubies, orientations)))


def maybe_reverse(p):
    return p[::-1] if random.random() < 0.5 else p


def gen_rand_pairs(avail_pieces):
    algs = set()

    for _ in range(1000):
        a, b = random.choice(avail_pieces), random.choice(avail_pieces)
        if a != b:
            algs.add((maybe_reverse(a), maybe_reverse(b)))

    return list(algs)


def maybe_rotate_corner(p: str) -> str:
    a = list(p)
    random.shuffle(a)
    return sort_face_precedence("".join(a))


def gen_rand_pairs_corners(avail_pieces):
    algs = set()

    for _ in range(1000):
        a, b = random.choice(avail_pieces), random.choice(avail_pieces)
        if a != b:
            algs.add((maybe_rotate_corner(a), maybe_rotate_corner(b)))

    return list(algs)


def get_edge_placeholder(remaining_edge_slots: set[str]) -> str:
    sticker = random.choice(tuple(remaining_edge_slots))
    remaining_edge_slots.discard(sticker)
    sticker: str = sticker[:: random.choice((-1, 1))]
    return sticker


def get_corner_placeholder(remaining_corner_slots: set[str]) -> str:
    sticker = random.choice(tuple(remaining_corner_slots))
    remaining_corner_slots.discard(sticker)
    sticker = maybe_rotate_corner(sticker)
    return sticker


def get_categorized_cycles(
    algs: list[Pair], piece_type: PieceType = "edge"
) -> defaultdict[Pair, list[Pair]]:
    categorized_cycles: defaultdict[Pair, list[Pair]] = defaultdict(list)
    buff = settings.dlin_buffers[piece_type]
    buffer_weight = {buf: i for i, buf in enumerate(buff)}

    for a, b in algs:
        ra, rb = rotate_to_buffer(a, buff), rotate_to_buffer(b, buff)
        x, y = sorted([ra, rb], key=lambda k: buffer_weight[k])
        categorized_cycles[Pair(x, y)].append(Pair(a, b))

    return categorized_cycles


def get_target_edge_state(
    target_edge_buffer, edge_cycles, parity, weakswap=False
) -> tuple[list[int], list[int]]:
    edge_ori = [0] * 12
    edge_perm = list(range(12))

    buffer_order = settings.dlin_buffers["edge"]  # don't want UF cycles from UL
    # all buffers after cur buffer without used targets
    remaining_slots = set(
        buffer_order[buffer_order.index(target_edge_buffer) + 1 :]
    ) - {rotate_to_buffer(p, buffer_order) for p in [*pair for pair in edge_cycles]}

    first_cycle_len = sample_first_cycle_length(12, len(edge_cycles))
    print("edges")
    print("given cycle len", first_cycle_len)

    if weakswap:
        # only cap by how many pieces exist, the swap below absorbs the parity
        first_cycle_len = min(
            first_cycle_len, len(remaining_slots) + 2 * len(edge_cycles)
        )
    elif not parity:
        first_cycle_len = min(10, first_cycle_len)
    elif first_cycle_len == 11:
        first_cycle_len = 10
    print("effective cycle len", first_cycle_len)

    placeholder_count = first_cycle_len // 2 - len(edge_cycles)
    combined_cycles = edge_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    parity_target = [None] * (first_cycle_len % 2)
    combined_cycles_flat = [
        *[*pair for pair in combined_cycles],
        *parity_target,
        target_edge_buffer,
    ]

    # NOTE: -------------------- PHASE 1 -----------------------
    last_loc = cur_loc = target_edge_buffer
    for sticker in combined_cycles_flat:
        if sticker is None:
            sticker: str = get_edge_placeholder(remaining_slots)

        edge_perm[i := CubeEdges[cur_loc].value] = CubeEdges[sticker].value
        # Get ori for edge after it gets placed (0 is oriented)
        edge_ori[i] = is_edge_ori(cur_loc) != is_edge_ori(sticker)

        last_loc = cur_loc
        cur_loc = sticker

    # Misorient buffer at the end of first the cycle?
    if remaining_slots:  # nothing to absorb the flip otherwise
        edge_ori[CubeEdges[last_loc].value] ^= random.getrandbits(1)

    # NOTE: -------------------- PHASE 2 -----------------------
    if not weakswap:
        swap = parity  # pseudoswap only when there's parity
    elif len(remaining_slots) >= 2:
        swap = random.getrandbits(1)  # weakswap: 50/50
    else:
        swap = (parity - first_cycle_len) % 2  # layout can't fix parity, so force it

    # layout parity is whatever makes the total edge parity equal `parity`
    layout_parity = (parity - first_cycle_len - swap) % 2

    ur = rotate_to_buffer("UR", buffer_order)
    edge_layout = get_random_layout(
        sorted(
            remaining_slots, key=lambda s: s == ur
        ),  # UR last, so the parity fix-up skips it
        sum(edge_ori) % 2,
        layout_parity,
        2,
    )

    for loc, (sticker, ori) in edge_layout.items():
        edge_perm[i := CubeEdges[loc].value] = CubeEdges[sticker].value
        edge_ori[i] = ori

    if swap:
        i, j = edge_perm.index(1), edge_perm.index(2)
        edge_perm[i] = 2
        edge_perm[j] = 1

    return edge_ori, edge_perm


def get_target_corner_state(
    target_corner_buffer, corner_cycles, parity
) -> tuple[list[int], list[int]]:
    corner_ori = [0] * 8
    corner_perm = list(range(8))

    first_cycle_len = sample_first_cycle_length(8, len(corner_cycles))
    print("corners")
    print("given cycle len", first_cycle_len)

    if not parity:
        first_cycle_len = min(6, first_cycle_len)
    elif parity and first_cycle_len == 6:
        first_cycle_len = 7

    print("effective cycle len", first_cycle_len)

    placeholder_count = first_cycle_len // 2 - len(corner_cycles)
    combined_cycles = corner_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    parity_target = [None] * (first_cycle_len % 2)
    combined_cycles_flat = [
        *[*pair for pair in combined_cycles],
        *parity_target,
        target_corner_buffer,
    ]

    buffer_order = settings.dlin_buffers["corner"]  # don't want UFR cycles from UFL
    # all buffers after cur buffer without used targets
    remaining_slots = set(
        buffer_order[buffer_order.index(target_corner_buffer) + 1 :]
    ) - {rotate_to_buffer(p, buffer_order) for p in [*pair for pair in corner_cycles]}

    # NOTE: -------------------- PHASE 1 -----------------------
    last_loc = cur_loc = target_corner_buffer
    for sticker in combined_cycles_flat:
        if sticker is None:
            sticker: str = get_corner_placeholder(remaining_slots)

        corner_perm[i := CubeCorners[cur_loc].value] = CubeCorners[sticker].value
        # Get ori for corner after it gets placed (0 is oriented)
        corner_ori[i] = (CORNER_ORI[sticker] - CORNER_ORI[cur_loc]) % 3

        last_loc = cur_loc
        cur_loc = sticker

    # Misorient buffer at the end of first the cycle?
    if remaining_slots:
        corner_ori[CubeCorners[last_loc].value] = random.randrange(3)

    # NOTE: -------------------- PHASE 2 -----------------------
    print(f"{ remaining_slots= }")
    corner_layout = get_random_layout(
        remaining_slots, sum(corner_ori) % 3, (first_cycle_len + parity) % 2, 3
    )

    for loc, (sticker, ori) in corner_layout.items():
        corner_perm[i := CubeCorners[loc].value] = CubeCorners[sticker].value
        corner_ori[i] = ori

    return corner_ori, corner_perm


def get_scramble_with_target_states(
    target_edge_buffer="UF",
    required_edge_pair_count=3,
    target_corner_buffer="UFR",
    required_corner_pair_count=2,
    weakswap=False,
):
    edge_buffer_order = settings.dlin_buffers["edge"]
    avail_edge_pieces = edge_buffer_order[
        edge_buffer_order.index(target_edge_buffer) + 1 :
    ]

    # generate random edge pairs
    edge_algs = gen_rand_pairs(avail_edge_pieces)
    categorized_cycles = get_categorized_cycles(edge_algs, "edge")
    edge_cycles = select_cycles(categorized_cycles, required_edge_pair_count)
    edge_cycle_letters = " ".join(
        convert_letterpairs(
            [a + b for a, b in edge_cycles],
            direction="loc_to_letter",
            letter_scheme=LetterScheme(),
            return_type="list",
        )
    )
    ui.result("Edge cycles names", edge_cycle_letters)
    # -------------

    # NOTE: we first decide "main" cycle then randomly pick the rest
    # This won't work for when we start doing it for floating tho
    # We will need to start using the buffer order to keep prebuffers normalized
    # get cycles

    corner_buffer_order = settings.dlin_buffers["corner"]
    avail_corner_pieces = corner_buffer_order[
        corner_buffer_order.index(target_corner_buffer) + 1 :
    ]
    # generate random corner pairs
    corner_algs = gen_rand_pairs_corners(avail_corner_pieces)
    categorized_cycles = get_categorized_cycles(corner_algs, "corner")
    corner_cycles = select_cycles(categorized_cycles, required_corner_pair_count)
    corner_cycle_letters = " ".join(
        convert_letterpairs(
            [a + b for a, b in corner_cycles],
            direction="loc_to_letter",
            letter_scheme=LetterScheme(),
            return_type="list",
        )
    )
    ui.result("Corner cycles names", corner_cycle_letters)

    # -------------------------------------- SOLVE CUBE --------------------------------------
    has_parity = random.getrandbits(1)
    print(f"{has_parity=}")

    # corner_cycles = [Pair("DBR", "UBL"), Pair("UBR", "DFR")]
    corner_ori, corner_perm = get_target_corner_state(
        target_corner_buffer, corner_cycles, parity=has_parity
    )

    edge_ori, edge_perm = get_target_edge_state(
        target_edge_buffer, edge_cycles, parity=has_parity, weakswap=weakswap
    )

    assert check_valid_perm(corner_perm) == check_valid_perm(edge_perm)

    print(
        "check has no parity",
        "corners",
        check_valid_perm(corner_perm),
        "edges",
        check_valid_perm(edge_perm),
    )
    assert check_valid_perm(corner_perm) == check_valid_perm(edge_perm)

    return solve_state(edge_ori, edge_perm, corner_ori, corner_perm)


scram = get_scramble_with_target_states("UF", 4, weakswap=True)
ui.result("Scramble", scram)


# corner_ori = [0] * 8
# corner_perm = list(range(8))
# print(len(corner_perm))
# corner_ori = [0, 1, 2, 0, 1, 2, 1, 2]
# print(sum(corner_ori))
# corner_perm = [1, 7, 6, 5, 2, 4, 3, 0]
#
#
# SOLVED_FACELETS = "UUUUUUUUURRRRRRRRRFFFFFFFFFDDDDDDDDDLLLLLLLLLBBBBBBBBB"
# print(SOLVED_FACELETS)
# scram = solve_state_corners(corner_ori, corner_perm)
# print(scram)
