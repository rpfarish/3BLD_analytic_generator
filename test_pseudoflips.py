import dlin


def check_for_flipped_UR(trace) -> bool:
    trace = trace["edge"]

    for cycle in trace:
        if cycle["buffer"] == "UR" and cycle["type"] == "misoriented":
            return True

    return False


with open("scrams.txt") as f:
    count = 0
    total = 0
    for line in f:
        line = line.strip()
        total += 1
        scramble = line
        norm = dlin.trace(scramble, swap=("UF", "UR"))

        swap = dlin.trace(scramble)
        if check_for_flipped_UR(norm) or check_for_flipped_UR(swap):
            count += 1


print(count, "/", total, count / total, "%")
