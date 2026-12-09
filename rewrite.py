import random
from collections import defaultdict
from enum import IntEnum
from math import exp

from Commands.commands import select_cycles
from dlin.tracer import rotate_to_buffer
from rewrite_cubestring import solve_state
from Settings.settings import Settings
from Ui.interface import CLIInterface

ui = CLIInterface()
settings = Settings(ui)


class CubeNamedStateEdges(IntEnum):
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


def should_not_be_ori(dest: bool, sticker: bool) -> int:
    return int(dest != sticker)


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


def get_random_layout(pieces, cur_ori_parity, cur_perm_parity, sides):
    pieces = list(pieces)
    cubies = random.sample(pieces, len(pieces))

    indices = {p: i for i, p in enumerate(pieces)}
    perm_parity = (
        sum(
            indices[cubies[i]] > indices[cubies[j]]
            for i in range(len(pieces))
            for j in range(i + 1, len(pieces))
        )
        % 2
    )

    if (cur_perm_parity + perm_parity) % 2:
        cubies[0], cubies[1] = cubies[1], cubies[0]

    orientations = [random.randrange(sides) for _ in pieces[:-1]]
    orientations.append((-cur_ori_parity - sum(orientations)) % sides)

    return dict(zip(pieces, zip(cubies, orientations)))


def check_valid_perm(state):
    state = list(state)
    res = 0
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


def maybe_reverse(p):
    return p[::-1] if random.random() < 0.5 else p


def gen_rand_pairs(avail_pieces):
    algs = set()

    for _ in range(1000):
        a, b = random.choice(avail_pieces), random.choice(avail_pieces)
        if a != b:
            algs.add((maybe_reverse(a), maybe_reverse(b)))

    return list(algs)


def get_categorized_cycles(algs):
    categorized_cycles = defaultdict(list)
    buff = settings.dlin_buffers["edge"]
    buffer_weight = {buf: i for i, buf in enumerate(buff)}

    for a, b in algs:
        ra, rb = rotate_to_buffer(a, buff), rotate_to_buffer(b, buff)
        x, y = sorted([ra, rb], key=lambda x: buffer_weight[x])
        categorized_cycles[(x, y)].append((a, b))

    return categorized_cycles


def get_scramble_with_target_states(target_buffer="UF", required_edge_pair_count=3):

    # TODO: switch this to be settings buffer or like from input for floating
    cur_loc = target_buffer
    required_pair_count = required_edge_pair_count
    edge_ori = [0] * 12
    edge_perm = list(range(12))

    buffer_order = settings.dlin_buffers["edge"]
    avail_pieces = buffer_order[buffer_order.index(cur_loc) + 1 :]

    # generate rancom pairs
    algs = gen_rand_pairs(avail_pieces)
    categorized_cycles = get_categorized_cycles(algs)
    cycles = select_cycles(categorized_cycles, required_pair_count)
    print(cycles)

    cycles_flat = [*pair for pair in cycles]

    remaining_edge_slots = set(avail_pieces)
    remaining_edge_slots.discard(cur_loc)

    # make cycle len even
    # TODO: Fix this 10 back to 11 after adding parity
    first_cycle_len = min(sample_first_cycle_length(12, required_pair_count), 10)
    is_odd = first_cycle_len % 2
    first_cycle_len -= first_cycle_len % 2

    placeholders = [None] * ((first_cycle_len - len(cycles_flat)) // 2)

    combined_cycles: list[tuple[str] | None] = cycles + placeholders
    random.shuffle(combined_cycles)

    combined_cycles_flat = [*(pair or (None, None)) for pair in combined_cycles]

    if is_odd:
        combined_cycles_flat.append(None)
    combined_cycles_flat.append(cur_loc)

    for p in cycles_flat:
        remaining_edge_slots.discard(rotate_to_buffer(p, buffer_order))

    last_loc = cur_loc
    for sticker in combined_cycles_flat:
        if sticker is None:
            sticker = random.choice(tuple(remaining_edge_slots))
            remaining_edge_slots.discard(sticker)
            inv = random.choice((-1, 1))
            sticker: str = sticker[::inv]

        i = CubeNamedStateEdges[cur_loc].value
        j = CubeNamedStateEdges[sticker].value

        # Get ori for edge after it gets placed (0 is oriented)
        edge_ori[i] = should_not_be_ori(is_edge_ori(cur_loc), is_edge_ori(sticker))
        edge_perm[i] = j
        last_loc = cur_loc

        cur_loc = sticker

    i = CubeNamedStateEdges[last_loc].value
    if random.random() < 0.5:
        print("FLIPPED CUR LOC")
        edge_ori[i] = 1 - edge_ori[i]

    # NOTE: we first decide "main" cycle then randomly pick the rest
    # This won't work for when we start doing it for floating tho
    # We will need to start using the buffer order to keep prebuffers normalized

    buffer_order = settings.buffer_order
    print(buffer_order)

    # TODO: make perm not just even
    layout = get_random_layout(remaining_edge_slots, sum(edge_ori) % 2, is_odd, 2)

    # apply second state random state generation
    for loc, (sticker, ori) in layout.items():
        i = CubeNamedStateEdges[loc].value
        j = CubeNamedStateEdges[sticker].value
        edge_ori[i] = ori
        edge_perm[i] = j

    if not check_valid_perm(edge_perm):
        *_, a, b = layout
        i = CubeNamedStateEdges[a].value
        j = CubeNamedStateEdges[b].value
        edge_perm[i], edge_perm[j] = edge_perm[j], edge_perm[i]

    return solve_state(edge_ori, edge_perm)


scram = get_scramble_with_target_states("UF", 3)
ui.result("Scramble", scram)
