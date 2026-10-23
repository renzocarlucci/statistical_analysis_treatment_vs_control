"""Named, independent random streams.

v2 drew every simulation from one shared generator, so switching any component
on or off changed the random numbers of all the others (e.g. skipping the
concordance analysis changed the max-t p-values). Here each component gets its
own stream derived from (seed, name): results of one component depend only on
the seed and on its own inputs.
"""

import zlib

import numpy as np


class Streams:
    def __init__(self, seed: int, prefix: str = ""):
        self.seed = int(seed)
        self.prefix = prefix

    def get(self, name: str) -> np.random.Generator:
        key = zlib.crc32(f"{self.prefix}{name}".encode("utf-8"))
        return np.random.default_rng(np.random.SeedSequence(entropy=self.seed, spawn_key=(key,)))

    def child(self, prefix: str) -> "Streams":
        """Streams for a sub-analysis (e.g. a sensitivity run) that never
        collide with the parent's."""
        return Streams(self.seed, f"{self.prefix}{prefix}/")
