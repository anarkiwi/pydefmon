"""One block of a real replay, run as its own 6502 code and as its playspec."""

from pysidtracker import SidImage
from pysidtracker.emu import run_to_rts_until
from pysidtracker.playspec import compile_program, elaborate
from pysidtracker.playspec.pyexec import controls

from pydefmon import DefmonPlayer
from pydefmon.spec import player_base

#: Replays whose blocks the specs are checked against.
TUNES = (
    "MUSICIANS/I/Ilkke/Glow_Worm.sid",
    "MUSICIANS/D/Demsky_Martin/Acid_Bassline.sid",
    "MUSICIANS/D/Dex-D/Short_Dream.sid",
    "MUSICIANS/I/Ilkke/Klotokok.sid",
)
STACK = range(0x100, 0x200)
CPU_SP = 0xF0


class SpecBlock:
    """The ``block`` (its first offset from the player base, and the offset after it)
    of the replay ``data``, with ``spec`` elaborated on ``binding_of(base)``.

    Writes to ``bus`` reach the CPU's memory; ``binding`` names its addresses.
    """

    def __init__(self, data: bytes, spec, binding_of, block):
        image = SidImage.from_bytes(data)
        flat = bytearray(0x10000)
        flat[image.load : image.load + len(image.image)] = image.image
        self.base = player_base(flat, image.load, image.load + len(image.image))
        self.binding = binding_of(self.base)
        self._player = player = DefmonPlayer(data)
        # pylint: disable=protected-access
        self._mpu, self.bus, self._mem = player._mpu, player._obs, player._mem
        self._first, self._after = (self.base + off for off in block)
        self._program = elaborate(spec, self.binding)
        self._frame = compile_program(self._program)

    def assert_agree(self) -> None:
        """Run the block as the spec on a copy of the memory and then on the CPU; the
        memory outside the stack page must agree."""
        spec_mem = bytearray(self._mem)
        self._frame(
            spec_mem.__getitem__,
            spec_mem.__setitem__,
            controls(self._program),
            None,
            {name[4:]: 0 for name in self._program.inputs},
        )
        self._mpu.sp = CPU_SP
        assert run_to_rts_until(
            self._mpu, self.bus, self._first, 0, {self._after}, 100_000
        )
        differing = [
            hex(a)
            for a in range(0x10000)
            if a not in STACK and self._mem[a] != spec_mem[a]
        ]
        assert not differing, differing[:8]
