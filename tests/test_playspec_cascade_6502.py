"""``specs/defmon_cascade.play`` against the replay's own sidTAB cascade.

The six cascade blocks run once on the CPU, with the row interpreter they call
replaced by an ``RTS``, and once as the spec on a copy of the same memory; the
memory outside the stack page must agree.
"""

import random

import pytest

from pysidtracker.playspec import parse

from pydefmon.spec import (
    spec_text,
    CASCADE_BLOCKS,
    RTS,
    SIDROW_ENTRY,
    cascade_binding,
)

from tests._support import tune_or_skip
from tests._support.specblock import SpecBlock

SPEC = parse(spec_text("defmon_cascade"))
# Replays assembled at $1000: elsewhere the jump lookup reads tables at the
# unrelocated address.
TUNES = (
    "MUSICIANS/D/Demsky_Martin/Acid_Bassline.sid",
    "MUSICIANS/D/Dex-D/Short_Dream.sid",
    "MUSICIANS/I/Ilkke/Klotokok.sid",
)
BLOCK = 0x31
BLOCKS = 6


@pytest.mark.parametrize("relpath", TUNES)
def test_cascade_spec_equals_the_6502_blocks(relpath):
    block = SpecBlock(tune_or_skip(relpath), SPEC, cascade_binding, CASCADE_BLOCKS)
    bus, binding, rng = block.bus, block.binding, random.Random(1)
    bus[block.base + SIDROW_ENTRY] = RTS
    for _ in range(300):
        for k in range(BLOCKS):
            bus[binding["counter"] + k * BLOCK] = rng.choice(
                (0, 0, 1, 2, 0x7F, 0x80, 0xFF, rng.randrange(256))
            )
            bus[binding["rowidx"] + k * BLOCK] = rng.randrange(256)
        for name in ("rows_lo", "rows_hi", "dl"):
            for row in range(256):
                low_hi_zero = name == "rows_hi" and rng.random() < 0.2
                bus[binding[name] + row] = 0 if low_hi_zero else rng.randrange(1, 256)
        block.assert_agree()
