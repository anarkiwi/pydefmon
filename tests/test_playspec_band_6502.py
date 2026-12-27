"""``specs/defmon_band.play`` against the replay's own SID write band.

Random voice records and routing and filter-mode operands are written into a real
tune; the band runs once on the CPU and once as the spec on a copy of the same
memory, and all of memory outside the stack page, must agree.
"""

import random

import pytest

from pysidtracker.playspec import parse

from pydefmon.spec import (
    spec_text,
    BAND_BLOCK,
    BAND_OFFSETS,
    VOICE_STRIDE,
    band_binding,
)

from tests._support import tune_or_skip
from tests._support.specblock import TUNES, SpecBlock

SPEC = parse(spec_text("defmon_band"))


@pytest.mark.parametrize("relpath", TUNES)
def test_band_spec_equals_the_6502_band(relpath):
    block = SpecBlock(tune_or_skip(relpath), SPEC, band_binding, BAND_BLOCK)
    bus, binding, rng = block.bus, block.binding, random.Random(1)
    for _ in range(300):
        for name in BAND_OFFSETS:
            for voice in range(3):
                bus[binding[name] + voice * VOICE_STRIDE] = rng.randrange(256)
        for register in range(0x19):
            bus[binding["sid"] + register] = rng.randrange(256)
        block.assert_agree()
