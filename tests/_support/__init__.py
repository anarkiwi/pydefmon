"""Test-only helpers. Not part of the public package.

Every download (HVSC tunes, the csdb defMON release, the author's 2008 builds)
goes through :mod:`pysidtracker.testing` into its one cache root, ``.tunecache``.
"""

import functools
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from typing import List, Optional, Tuple

from jennings.assembler import Assembler
from jennings.devices.mpu6502 import MPU
from pypsid import write_psid
from pysidtracker import native_decrunch
from pysidtracker.testing import (
    TuneFetchError,
    default_cache,
    fetch_archive_member,
    fetch_prgs,
    resolve_tune,
)

_SYNTH_LOAD = 0x1000
_SYNTH_PLAY = 0x1020
_SYNTH_INIT = "LDA #$0F\nSTA $D418\nLDA #$21\nSTA $D404\nRTS"
_SYNTH_STEP = "INC $D400\nRTS"

assemble = Assembler(MPU()).assemble_program


def synthetic_replay(
    init: str = _SYNTH_INIT, play: str = _SYNTH_STEP, songs: int = 1, start_song=1
) -> bytes:
    """A minimal but *runnable* PSID replay, with no copyrighted HVSC material.

    ``init`` (at ``$1000``) and ``play`` (at ``$1020``) are 6502 source, so the
    DefmonPlayer jennings path (init + play + snapshot) runs offline. By default
    init seeds volume ($D418=$0F) and V0 control ($D404=$21) and play increments
    V0 freq-lo ($D400) every call, giving a deterministic grid.
    """
    image = bytearray(0x40)
    for org, source in ((_SYNTH_LOAD, init), (_SYNTH_PLAY, play)):
        code = assemble(source, org)[0]
        image[org - _SYNTH_LOAD : org - _SYNTH_LOAD + len(code)] = code
    return write_psid(
        load=_SYNTH_LOAD,
        init=_SYNTH_LOAD,
        play=_SYNTH_PLAY,
        image=bytes(image),
        songs=songs,
        start_song=start_song,
    )


# The curated list of DefMon .sid replays (relative to C64Music) the corpus
# tests exercise. Committed (paths only, no tune bytes).
CORPUS_LIST = Path(__file__).resolve().parent / "defmon_corpus.txt"


def corpus_relpaths() -> List[str]:
    """Return the committed list of DefMon ``.sid`` relative paths."""
    return CORPUS_LIST.read_text(encoding="ascii").split()


def resolve_corpus() -> List[Tuple[str, Path]]:
    """Every listed DefMon tune resolved to a local file; unreachable ones omitted."""
    return [(rel, p) for rel in corpus_relpaths() if (p := resolve_tune(rel))]


#: The editor worktunes the defMON release ships (:func:`fixture_path` names).
WORKTUNES = (
    "automatas2017.prg",
    "dansa_in.prg",
    "f7sus4_ngc1277.prg",
    "glow_worm.prg",
    "hive_machines.prg",
    "matsam0t.prg",
    "mondaynight2017.prg",
    "radio_robon95.prg",
    "vacuole.prg",
)


def tune_or_skip(relpath: str) -> bytes:
    """The HVSC tune ``relpath``; skips the test when it is unreachable."""
    import pytest  # pylint: disable=import-outside-toplevel

    path = resolve_tune(relpath)
    if path is None:
        pytest.skip(f"tune {relpath} unavailable (offline, not cached)")
    return path.read_bytes()


# The official defMON V20201008 release on csdb (https://csdb.dk/release/?id=196474),
# a .zip of two .d64 disk images. The editor .prg workfiles it ships are the only
# fixtures that exercise the $D6C9 LOAD codec and the .prg reader/edit/round-trip
# API; HVSC carries the .sid replays, not these. The tunes are copyright and never
# committed.
DEFMON_RELEASE_URL = "https://csdb.dk/getinternalfile.php/204680/defmon-20201008.zip"
DEFMON_RELEASE_D64 = "defmon-withtunes.d64"
DEFMON_EDITOR_D64 = "defmon-20201008.d64"
DEFMON_STATIC_SHA256 = (
    "bc78644c5597a91b86df54aabcc6fbc76ccedf5bf0f3ddc63ac475dc6527b329"
)


def _sanitize(name: str) -> str:
    """Map a PETSCII disk filename to a stable lowercase ``[a-z0-9_]`` stem."""
    keep = [c if c.isalnum() else "_" for c in name.lstrip(".").strip().lower()]
    out = "".join(keep).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    return out or "tune"


def _atomic_write(dst: Path, data: bytes) -> None:
    """Write ``data`` to ``dst`` via a temp file + rename (xdist-safe)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(dst.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, dst)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def fixture_path(name: str) -> Path:
    """The defMON release's ``name`` workfile (a sanitised ``.prg`` name), or raise.

    The release ``.d64`` is fetched once into the cache's ``disks/``
    (:func:`pysidtracker.testing.fetch_prgs`) and its workfiles extracted beside
    it. Raises :class:`FileNotFoundError` when the release is unreachable
    (offline) or has no such file, so callers ``skipTest``.
    """
    dst = default_cache("disks") / "defmon-withtunes" / name
    if dst.exists():
        return dst
    try:
        prgs = fetch_prgs(DEFMON_RELEASE_URL, member=DEFMON_RELEASE_D64)
    except TuneFetchError as exc:
        raise FileNotFoundError(f"cannot fetch defMON fixtures: {exc}") from exc
    for f in prgs:
        if f"{_sanitize(f.name)}.prg" == name:
            _atomic_write(dst, f.prg)
            return dst
    raise FileNotFoundError(f"no fixture {name!r} in the defMON release")


def _decrunched(name: str, sha256: str, prg) -> Optional[bytes]:
    """The 64K image ``native_decrunch`` unpacks from ``prg()``, verified and cached.

    Cached as ``disks/name`` while its SHA-256 is ``sha256``; ``None`` when
    ``prg()`` returns none (offline). Raises :class:`ValueError` when none of them
    decrunches to ``sha256`` (a decrunch regression, not an offline runner).
    """
    dst = default_cache("disks") / name
    if dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest() == sha256:
        return dst.read_bytes()
    candidates = prg()
    for data in candidates:
        image = native_decrunch(data)
        flat = bytes(image.mem) if image is not None else b""
        if hashlib.sha256(flat).hexdigest() == sha256:
            _atomic_write(dst, flat)
            return flat
    if candidates:
        raise ValueError(f"no {name} candidate decrunches to SHA-256 {sha256}")
    return None


def _editor_prgs():
    try:
        prgs = fetch_prgs(DEFMON_RELEASE_URL, member=DEFMON_EDITOR_D64)
    except TuneFetchError:
        return []
    return [f.prg for f in prgs if f.name.lstrip(".").upper().startswith("DEFMON")]


@functools.cache
def editor_image_bytes() -> Optional[bytes]:
    """64K defMON V20201008 editor RAM image (packing oracle), or ``None`` offline."""
    return _decrunched("defmon-static.bin", DEFMON_STATIC_SHA256, _editor_prgs)


# Prehistoric 2008 defMON builds (issue #39), the author's oldversions.zip.
PREHISTORIC_ZIP_URL = (
    "https://defmon.vandervecken.com/lib/exe/fetch.php?media=download:oldversions.zip"
)
PREHISTORIC_ZIP_SHA256 = (
    "830cc74b31efceb07b61c0b764e3d6b2798993175846b81176498b50b449c09a"
)
PREHISTORIC_56_BLOCKS = "defmon-56blocks.prg"
PREHISTORIC_56_BLOCKS_SHA256 = (
    "82cfa197e89520363002c61ba415863f5b6ef0782b8446ae907f013c63ed7a7e"
)
# 64K RAM image decrunched from the PRG via native_decrunch; pins reproducibility.
PREHISTORIC_56_BLOCKS_MEM_SHA256 = (
    "4504fbc59a6bc1462fbd834f0a8c536e8c60ee3df2752a52176ad88bc4744a24"
)


def _prehistoric_prg():
    try:
        path = fetch_archive_member(
            PREHISTORIC_ZIP_URL,
            PREHISTORIC_ZIP_SHA256,
            PREHISTORIC_56_BLOCKS,
            PREHISTORIC_56_BLOCKS_SHA256,
            archive_name="oldversions.zip",
        )
    except TuneFetchError:
        return []
    return [path.read_bytes()]


@functools.cache
def prehistoric_56block_image() -> Optional[bytes]:
    """64K decrunched RAM image of the 2008 56-block defMON build, or ``None``.

    The zip and PRG are SHA-256-pinned (:func:`fetch_archive_member` raises
    ``ChecksumMismatch`` on a changed pin) and the decrunched image is checked
    against :data:`PREHISTORIC_56_BLOCKS_MEM_SHA256`.
    """
    return _decrunched(
        "defmon-56blocks.dcr.bin", PREHISTORIC_56_BLOCKS_MEM_SHA256, _prehistoric_prg
    )


def editor_player(song_text: str):
    """A :class:`~pydefmon.DefmonPlayer` of ``song_text`` (the song grammar) on the
    editor's own player; raises ``unittest.SkipTest`` without the editor image.
    """
    # pylint: disable-next=import-outside-toplevel
    from pydefmon import DefmonPlayer, Tune
    from pydefmon._worktune_oracle import (  # pylint: disable=import-outside-toplevel
        editor_replay,
    )

    editor = editor_image_bytes()
    if editor is None:
        raise unittest.SkipTest("defMON editor image unavailable")
    prg = Tune.parse(song_text).to_song().to_bytes()
    return DefmonPlayer(editor_replay(editor, prg))


def editor_grid(song_text: str, frames: int) -> list:
    """``frames`` SID register frames of ``song_text`` (the song grammar) on the
    editor's own player; raises ``unittest.SkipTest`` without the editor image.
    """
    return editor_player(song_text).render_grid(frames)


def _emu_player(cls, data: bytes, subtune: "int | None"):
    # pylint: disable=import-outside-toplevel
    from pysidtracker import SidImage
    from pysidtracker import registers as reg
    from pysidtracker.cadence import playroutine_cadence

    image = SidImage.from_bytes(data)
    header = image.header
    init = header.init_address or header.real_load_address
    if subtune is None:
        subtune = (header.start_song or 1) - 1
    return cls(
        image.image,
        image.load,
        init,
        header.play_address or init,
        subtune,
        illegal_opcodes=True,
        sid_model=reg.sid_model_for_flags(header.flags),
        cycles_per_frame=playroutine_cadence(image, subtune=subtune).cycles_per_call,
    )


def replay_player(data: bytes, *, subtune: "int | None" = None):
    """The replay ``data`` on the CPU alone: an :class:`~pysidtracker.EmuPlayer`, which
    misses an interrupt that arrives while the previous play call still runs;
    ``subtune`` is 0-based (default: the start song).
    """
    # pylint: disable=import-outside-toplevel
    from pysidtracker import EmuPlayer

    return _emu_player(EmuPlayer, data, subtune)


def every_call_player(data: bytes, *, subtune: "int | None" = None):
    """The replay ``data`` on the CPU alone, with every play call run: the interrupt the
    real one misses is delivered, as the playspec-backed player delivers it."""
    # pylint: disable=import-outside-toplevel
    from functools import partial
    from unittest import mock

    from pysidtracker import EmuPlayer, oracle
    from pysidtracker.emu import run_to_rts, wire_mpu

    class EveryCall(EmuPlayer):
        """An ``EmuPlayer`` that never drops a play call, on the stepping engine
        (callers count the routines it enters through ``step``)."""

        def _init(self, subtune):
            with mock.patch.object(oracle, "wire_mpu", partial(wire_mpu, native=False)):
                super()._init(subtune)

        def _frame(self):
            if self._period:
                self._mpu.processorCycles = max(self._mpu.processorCycles, self._due)
                self._due += self._period
            run_to_rts(self._mpu, self._obs, self._play_addr, 0, self._max_cycles)

    return _emu_player(EveryCall, data, subtune)


def aligned_modulo_missed_irqs(real, ours, *, max_lead: int = 4):
    """The number of frames ``real`` dropped, if ``ours`` is ``real`` with those calls
    played, else ``None``.

    A dropped frame repeats the one before it; ``ours`` plays that call, so the rest of
    ``real`` is ``ours`` one frame later for each drop. ``ours`` may lead ``real`` by up to
    ``max_lead`` silent frames and run longer.
    """
    if not ours:
        return None
    for lead in range(max_lead + 1):
        if lead and (lead > len(ours) or ours[lead - 1] != ours[0]):
            break
        drops, i, j = 0, 0, lead
        while i < len(real) and j < len(ours):
            if real[i] == ours[j]:
                i, j = i + 1, j + 1
            elif i and real[i] == real[i - 1]:
                i, drops = i + 1, drops + 1
            else:
                break
        if i == len(real):
            return drops
    return None


#: The bits of each SID register the chip ignores: the high nibble of each pulse-width high
#: byte and the high five bits of the cutoff's low byte.
UNUSED = {3: 0x0F, 10: 0x0F, 17: 0x0F, 21: 0x07}


def audible(registers) -> tuple:
    """The 25 ``registers`` with the bits the chip ignores cleared."""
    return tuple(r & UNUSED.get(i, 0xFF) for i, r in enumerate(registers))


def replay_state(mem, entry: int) -> dict:
    """The player variables the spec holds as state, by the name ``SpecPlayer.state`` takes,
    as the replay's memory ``mem`` has them for the copy of the player entered at ``entry``.
    """
    # pylint: disable=import-outside-toplevel
    from pydefmon.spec import SBC_IMM, entry_base, player_places, state_addresses

    places = player_places(mem, entry_base(mem, entry), entry)
    out = {
        key: sum(mem[a] << 8 * i for i, a in enumerate(addresses))
        for key, addresses in state_addresses(places).items()
    }
    out["falling"] = mem[places["op_hi"]] == SBC_IMM
    return out


def assert_same_every_call(plain, other, frames: int) -> None:
    """Play ``frames`` calls of both players; after each, what the chip can hear and every
    player variable must be equal. ``other`` is a :class:`~pysidtracker.playspec.SpecPlayer`
    holding the variables as state, ``plain`` the replay's own 6502 holding them in memory:
    the spec must have run exactly as many times as ``plain`` entered one of the spec's
    entries (an entry reached from inside an entered routine is part of it), and at least
    once.
    """
    # pylint: disable=protected-access
    runs, hits, inside = [0], [0], [None]
    run, entries, step = other._run, other._entries(), plain._mpu.step

    def counting_run(address):
        runs[0] += 1
        run(address)

    def counting_step():
        mpu = plain._mpu
        if inside[0] is not None and mpu.sp > inside[0]:
            inside[0] = None
        if inside[0] is None and mpu.pc in entries:
            hits[0] += 1
            inside[0] = mpu.sp
        return step()

    other._run, plain._mpu.step = counting_run, counting_step
    for frame in range(frames):
        inside[0] = None
        plain.play_frame()
        other.play_frame()
        assert audible(plain.snapshot()) == audible(other.snapshot()), f"call {frame}"
        want = replay_state(plain._mem, other.entry)
        have = {key: other.state(key) for key in want}
        assert have == want, f"variables at call {frame}"
    assert runs[0] == hits[0] > 0, f"the spec ran {runs[0]} times, the replay {hits[0]}"
