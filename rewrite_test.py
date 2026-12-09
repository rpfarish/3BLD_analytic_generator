import sys

from dlin import trace
from rewrite import combined_cycles_flat, cycles_flat, scram

t = trace(scram)
print(t)
c = combined_cycles_flat.copy()
c.pop()
print(t["edge"][0])
q = t["edge"][0]["targets"]
idxs = [i for i, haha in enumerate(c) if haha is None]
idxs.reverse()
print("q", q, "c", c)
for i in idxs:
    c.pop(i)

for i in idxs:
    q.pop(i)

print(c, q)
assert q == c


for sticker in cycles_flat:
    assert sticker in q and sticker in c

sys.exit(t["edge"][0]["parity"])
