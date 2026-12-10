import random
from collections import defaultdict
from enum import IntEnum
from math import exp
from typing import Literal, NamedTuple

from dlin.tracer import rotate_to_buffer
from Letterscheme.letterscheme import LetterScheme, convert_letterpairs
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


def get_random_edge_layout(pieces, cur_ori_parity, cur_perm_parity, sides):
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


def get_edge_placeholder(remaining_edge_slots: set[str]) -> str:
    sticker = random.choice(tuple(remaining_edge_slots))
    remaining_edge_slots.discard(sticker)
    sticker: str = sticker[:: random.choice((-1, 1))]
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
    target_edge_buffer, edge_cycles
) -> tuple[list[int], list[int]]:
    edge_ori = [0] * 12
    edge_perm = list(range(12))
    buffer_order = settings.dlin_buffers["edge"]

    first_cycle_len = min(sample_first_cycle_length(12, len(edge_cycles)), 10)
    is_cycle_odd = first_cycle_len % 2
    first_cycle_len -= first_cycle_len % 2

    placeholder_count = first_cycle_len // 2 - len(edge_cycles)
    combined_cycles = edge_cycles + [(None, None)] * placeholder_count
    random.shuffle(combined_cycles)

    combined_cycles_flat = [*pair for pair in combined_cycles]

    if is_cycle_odd:
        combined_cycles_flat.append(None)
    combined_cycles_flat.append(target_edge_buffer)

    # all buffers after cur buffer without used targets
    remaining_slots = set(
        buffer_order[buffer_order.index(target_edge_buffer) + 1 :]
    ) - {rotate_to_buffer(p, buffer_order) for p in [*pair for pair in edge_cycles]}

    # NOTE: -------------------- PHASE 1 -----------------------
    last_loc = cur_loc = target_edge_buffer
    for sticker in combined_cycles_flat:
        if sticker is None:
            sticker: str = get_edge_placeholder(remaining_slots)

        i = CubeEdges[cur_loc].value
        j = CubeEdges[sticker].value

        # Get ori for edge after it gets placed (0 is oriented)
        edge_ori[i] = is_edge_ori(cur_loc) != is_edge_ori(sticker)
        edge_perm[i] = j

        last_loc = cur_loc
        cur_loc = sticker

    edge_ori[CubeEdges[last_loc].value] ^= random.getrandbits(1)

    # NOTE: -------------------- PHASE 2 -----------------------
    edge_layout = get_random_edge_layout(
        remaining_slots, sum(edge_ori) % 2, is_cycle_odd, 2
    )

    for loc, (sticker, ori) in edge_layout.items():
        i = CubeEdges[loc].value
        j = CubeEdges[sticker].value
        edge_ori[i] = ori
        edge_perm[i] = j

    return edge_ori, edge_perm


def get_scramble_with_target_states(
    target_edge_buffer="UF", required_edge_pair_count=3
):

    edge_buffer_order = settings.dlin_buffers["edge"]
    avail_edge_pieces = edge_buffer_order[
        edge_buffer_order.index(target_edge_buffer) + 1 :
    ]

    # generate random pairs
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
    # ui.result("Edge cycles", edge_cycles)
    ui.result("Edge cycles names", edge_cycle_letters)
    # -------------

    # NOTE: we first decide "main" cycle then randomly pick the rest
    # This won't work for when we start doing it for floating tho
    # We will need to start using the buffer order to keep prebuffers normalized
    # get cycles
    has_parity = random.getrandbits(1)

    edge_ori, edge_perm = get_target_edge_state(target_edge_buffer, edge_cycles)

    return solve_state(edge_ori, edge_perm)


scram = get_scramble_with_target_states("UF", 3)
ui.result("Scramble", scram)
