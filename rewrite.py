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


def get_random_layout(pieces, cur_ori_sum, leftover_perm_parity, sides):
    """
    Uniformly random layout of the leftover pieces.

    leftover_perm_parity is the parity (0 even, 1 odd) the leftover permutation
    must have. If the shuffle lands on the wrong parity, two leftover pieces
    are exchanged. A fixed transposition maps wrong parity perms 1:1 onto right
    parity perms, so the result stays uniform. This needs at least 2 leftover
    pieces, which plan_cycles guarantees.
    """
    pieces = list(pieces)
    n = len(pieces)

    cubies = pieces[:]
    parity = 0
    for i in range(n - 1, 0, -1):
        j = random.randint(0, i)
        if i != j:
            cubies[i], cubies[j] = cubies[j], cubies[i]
            parity ^= 1

    if parity != leftover_perm_parity:
        if n < 2:
            raise ValueError("Leftover parity fix needs at least 2 leftover pieces")
        cubies[0], cubies[1] = cubies[1], cubies[0]

    orientations = [random.randrange(sides) for _ in range(n - 1)]
    orientations.append((-cur_ori_sum - sum(orientations)) % sides)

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


GROUP_SIZES = (1, 2, 3, 4, 5)
GROUP_WEIGHTS = (4, 2, 3, 1, 1)


def cycle_pad(g: int) -> int:
    """
    Pool pieces a cycle of g earlier pieces needs to end up odd in length
    (an odd length cycle has an even number of targets, so no parity) and at
    least 3 long.
    """
    if g == 0:
        return 0
    if g == 1:
        return 2
    return 1 - g % 2


def random_partition(pieces: list[str]) -> list[list[str]]:
    """Randomly split earlier pieces into cycle groups. Each group starts at its earliest buffer."""
    order = {p: i for i, p in enumerate(pieces)}
    left = pieces[:]
    random.shuffle(left)
    groups = []
    while left:
        size = min(random.choices(GROUP_SIZES, GROUP_WEIGHTS)[0], len(left))
        group, left = left[:size], left[size:]
        groups.append(sorted(group, key=order.__getitem__))
    return sorted(groups, key=lambda g: order[g[0]])


def plan_earlier_groups(
    earlier: list[str], pool: int, solved_chance: float
) -> tuple[list[list[str]], list[str]]:
    """
    Every piece before the target buffer must be unsolved and inside a cycle.
    At most one is left solved (with probability solved_chance). Cycles can
    pass through other earlier pieces, so covering them costs few pool pieces:
    only the padding from cycle_pad.

    Tries to leave 2 pool pieces over for the target cycle / leftover swap, then
    settles for using the whole pool. Only if neither can cover everything
    are pieces left solved (as few as possible).
    """
    want = int(bool(earlier) and random.random() < solved_chance)
    counts = [want, *(c for c in range(len(earlier) + 1) if c != want)]

    for n_solved in counts:
        for limit in (pool - 2, pool):
            solved = random.sample(earlier, n_solved)
            pieces = [p for p in earlier if p not in solved]
            # one cycle through every piece is the cheapest, so it's the last resort
            tries = [random_partition(pieces) for _ in range(30)]
            tries.append([pieces] if pieces else [])
            for groups in tries:
                if sum(cycle_pad(len(g)) for g in groups) <= limit:
                    return groups, solved

    return [], list(earlier)


def plan_cycles(
    buffer_order: list[str],
    target_buffer: str,
    pair_count: int,
    parity: int,
    solved_chance: float,
    attempts: int = 200,
) -> tuple[int, list[list[str]], list[str], int]:
    """
    Returns (target cycle length excl. buffer, earlier cycle groups, earlier
    pieces left solved, pieces left over for the final shuffle).

    The earlier cycles are planned first and reserve their pool pieces, then
    the target cycle is sized from what's left.

    The final shuffle fixes parity with a swap of two leftover pieces, which
    needs 2 leftover pieces. With fewer, the target cycle must already have the
    right parity.
    If that can't be arranged the whole plan is re-rolled.
    """
    split = buffer_order.index(target_buffer)
    earlier = buffer_order[:split]
    n_after = len(buffer_order) - split - 1
    pool = n_after - 2 * pair_count

    for attempt in range(attempts):
        # late attempts force the one allowed solved piece, which frees pool
        # pieces for the leftover swap when parity can't be matched otherwise
        chance = solved_chance if attempt < attempts // 2 else 1.0
        groups, solved = plan_earlier_groups(earlier, pool, chance)
        avail = n_after - sum(cycle_pad(len(g)) for g in groups)

        first_len = sample_first_cycle_length(avail + 1, pair_count)
        spare = avail - first_len

        if spare < 2 and first_len % 2 != parity:
            if spare == 1:
                first_len += 1
            elif first_len > 2 * pair_count:
                first_len -= 1
            else:
                continue
            spare = avail - first_len

        return first_len, groups, solved, spare

    raise ValueError(
        f"Can't satisfy parity for {target_buffer} with {pair_count} target pairs"
    )


def get_earlier_chains(
    groups: list[list[str]], spare: int, orient, long_chance: float = 0.25
) -> dict[str, list[str | None]]:
    """
    One perfect cycle (odd length, closed so oriented) per group. Each cycle
    starts at the group's earliest buffer, passes through the group's other
    earlier pieces, and is padded with pool placeholders (None). Upgrades to a
    cycle 2 longer only use spare pieces beyond the 2 kept for the leftover swap.
    """
    chains = {}
    extra = spare - 2
    for start, *others in groups:
        pad = cycle_pad(len(others) + 1)
        if extra >= 2 and random.random() < long_chance:
            pad += 2
            extra -= 2
        body = [orient(p) for p in others] + [None] * pad
        random.shuffle(body)
        chains[start] = body + [start]
    return chains


def pseudo_swap_edges(edge_perm: list[int], edge_ori: list[int]) -> None:
    """
    The pseudo swap: exchange the pieces in the UR and UF slots (edge_perm
    indices 1 and 2), each piece keeping its orientation. The edge state is
    built as an even perm; this makes it odd, so the solver mentally swaps UF
    and UR back first, memos the even state, and finishes with the parity alg.
    """
    a, b = CubeEdges.UR.value, CubeEdges.UF.value
    edge_perm[a], edge_perm[b] = edge_perm[b], edge_perm[a]
    edge_ori[a], edge_ori[b] = edge_ori[b], edge_ori[a]


def get_target_edge_state(
    target_edge_buffer, edge_cycles, parity, solved_chance=1 / 24
) -> tuple[list[int], list[int]]:
    edge_ori = [0] * 12
    edge_perm = list(range(12))

    buffer_order = settings.dlin_buffers["edge"]  # don't want UF cycles from UL
    after_buffer = buffer_order[buffer_order.index(target_edge_buffer) + 1 :]
    # all buffers after cur buffer without used targets
    remaining_slots = set(after_buffer) - {
        rotate_to_buffer(p, buffer_order) for p in [*pair for pair in edge_cycles]
    }

    # the edge state is built even, the pseudo swap at the end adds the parity
    first_cycle_len, groups, solved, spare = plan_cycles(
        buffer_order, target_edge_buffer, len(edge_cycles), 0, solved_chance
    )
    print("edges")
    print("effective cycle len", first_cycle_len)
    print("earlier cycles", groups, "| solved before target", solved)

    placeholder_count = first_cycle_len // 2 - len(edge_cycles)
    combined_cycles = edge_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    parity_target = [None] * (first_cycle_len % 2)
    combined_cycles_flat = [
        *[*pair for pair in combined_cycles],
        *parity_target,
        target_edge_buffer,
    ]

    chains = {target_edge_buffer: combined_cycles_flat} | get_earlier_chains(
        groups, spare, maybe_reverse
    )

    # NOTE: -------------------- PHASE 1 -----------------------
    for buffer, chain in chains.items():
        cur_loc = buffer
        for sticker in chain:
            if sticker is None:
                sticker: str = get_edge_placeholder(remaining_slots)

            edge_perm[i := CubeEdges[cur_loc].value] = CubeEdges[sticker].value
            # Get ori for edge after it gets placed (0 is oriented)
            edge_ori[i] = is_edge_ori(cur_loc) != is_edge_ori(sticker)

            cur_loc = sticker

    # Misorient buffer at the end of the first cycle? (slot holding the buffer piece)
    if remaining_slots:  # nothing to absorb the flip otherwise
        edge_ori[edge_perm.index(CubeEdges[target_edge_buffer].value)] ^= (
            random.getrandbits(1)
        )

    # NOTE: -------------------- PHASE 2 -----------------------
    edge_layout = get_random_layout(
        remaining_slots,
        sum(edge_ori) % 2,
        first_cycle_len % 2,
        2,
    )

    for loc, (sticker, ori) in edge_layout.items():
        edge_perm[i := CubeEdges[loc].value] = CubeEdges[sticker].value
        edge_ori[i] = ori

    # NOTE: -------------------- PSEUDO SWAP -----------------------
    if parity:
        pseudo_swap_edges(edge_perm, edge_ori)

    return edge_ori, edge_perm


def get_target_corner_state(
    target_corner_buffer, corner_cycles, parity, solved_chance=1 / 24
) -> tuple[list[int], list[int]]:
    corner_ori = [0] * 8
    corner_perm = list(range(8))

    buffer_order = settings.dlin_buffers["corner"]  # don't want UFR cycles from UFL
    after_buffer = buffer_order[buffer_order.index(target_corner_buffer) + 1 :]
    # all buffers after cur buffer without used targets
    remaining_slots = set(after_buffer) - {
        rotate_to_buffer(p, buffer_order) for p in [*pair for pair in corner_cycles]
    }

    first_cycle_len, groups, solved, spare = plan_cycles(
        buffer_order, target_corner_buffer, len(corner_cycles), parity, solved_chance
    )
    print("corners")
    print("effective cycle len", first_cycle_len)
    print("earlier cycles", groups, "| solved before target", solved)

    placeholder_count = first_cycle_len // 2 - len(corner_cycles)
    combined_cycles = corner_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    parity_target = [None] * (first_cycle_len % 2)
    combined_cycles_flat = [
        *[*pair for pair in combined_cycles],
        *parity_target,
        target_corner_buffer,
    ]

    chains = {target_corner_buffer: combined_cycles_flat} | get_earlier_chains(
        groups, spare, maybe_rotate_corner
    )

    # NOTE: -------------------- PHASE 1 -----------------------
    for buffer, chain in chains.items():
        cur_loc = buffer
        for sticker in chain:
            if sticker is None:
                sticker: str = get_corner_placeholder(remaining_slots)

            corner_perm[i := CubeCorners[cur_loc].value] = CubeCorners[sticker].value
            # Get ori for corner after it gets placed (0 is oriented)
            corner_ori[i] = (CORNER_ORI[sticker] - CORNER_ORI[cur_loc]) % 3

            cur_loc = sticker

    # Misorient buffer at the end of the first cycle?
    if remaining_slots:
        corner_ori[corner_perm.index(CubeCorners[target_corner_buffer].value)] = (
            random.randrange(3)
        )

    # NOTE: -------------------- PHASE 2 -----------------------
    print(f"{ remaining_slots= }")
    # leftover shuffle, swapping two leftover corners if the parity doesn't match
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

    # NOTE: we first decide the "main" cycle for the target buffer, then every
    # unsolved buffer before it gets its own perfect cycle, then whatever is
    # left over is randomized. With parity, edges get the UF/UR pseudo swap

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

    solved_chance = 1 / 24
    corner_ori, corner_perm = get_target_corner_state(
        target_corner_buffer,
        corner_cycles,
        parity=has_parity,
        solved_chance=solved_chance,
    )

    edge_ori, edge_perm = get_target_edge_state(
        target_edge_buffer, edge_cycles, parity=has_parity, solved_chance=solved_chance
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


scram = get_scramble_with_target_states(
    "UL", 2, target_corner_buffer="RDF", required_corner_pair_count=1, weakswap=True
)
ui.result("Scramble", scram)
# with open("scrams.txt", "a") as f:
#     print(scram, file=f)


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
