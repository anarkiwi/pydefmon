"""``specs/defmon_walker.play`` against the replay's own arranger walker.

Random arranger pages, pointer tables, cursor and loop state are written into a
real tune; the walker runs once on the CPU and once as the spec on a copy of the
same memory, and all of memory outside the stack page, must agree.
"""

import random

import pytest

from pysidtracker.playspec import parse

from pydefmon.spec import spec_text, WALKER_BLOCK, walker_binding

from tests._support import tune_or_skip
from tests._support.specblock import TUNES, SpecBlock

SPEC = parse(spec_text("defmon_walker"))


def _arranger_page(rng):
    """256 arranger bytes, a quarter of them with bit 7 set (jump rows)."""
    return [
        rng.randrange(0x80, 0x100) if rng.random() < 0.25 else rng.randrange(0x80)
        for _ in range(256)
    ]


@pytest.mark.parametrize("relpath", TUNES)
def test_walker_spec_equals_the_6502_walker(relpath):
    block = SpecBlock(tune_or_skip(relpath), SPEC, walker_binding, WALKER_BLOCK)
    bus, binding, rng = block.bus, block.binding, random.Random(1)
    for _ in range(400):
        for name in ("v1", "v2", "v3"):
            for row, value in enumerate(_arranger_page(rng)):
                bus[binding[name] + row] = value
        for offset in range(256):
            bus[binding["ptr_lo"] + offset] = rng.randrange(256)
        bus[binding["trigger"]] = rng.choice((0x00, 0x7F, 0x80, 0x83, 0x8F, 0xFF))
        cursor = rng.randrange(256)
        bus[binding["cursor"]] = cursor
        bus[binding["owner"]] = rng.choice((cursor, cursor, 0, rng.randrange(256)))
        bus[binding["count"]] = rng.choice((0, 1, 2, rng.randrange(256)))
        block.assert_agree()
