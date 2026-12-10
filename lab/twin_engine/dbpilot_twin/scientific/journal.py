"""Sorgu sonucu doğrulanmış çağrılar için sabit boyutlu ham kayıt."""

from struct import Struct


RECORD = Struct("<IHdddd")
TIMINGS = ("client_us", "begin_us", "rollback_us", "commit_us")
SPOOL_RECORDS = 512


class PackedJournal:
    def __init__(self, stream, capacity, *, spool=False):
        self.stream = stream
        self.buffer = bytearray(RECORD.size * (SPOOL_RECORDS if spool else capacity))
        self.spool = spool
        self.position = 0

    def append(self, ordinal, recipe, timing):
        RECORD.pack_into(self.buffer, self.position, ordinal, recipe, timing["client_us"],
                         timing.get("begin_us", -1), timing.get("rollback_us", -1), timing.get("commit_us", -1))
        self.position += RECORD.size
        if self.spool and self.position == len(self.buffer):
            self.flush()

    def flush(self):
        if self.position:
            if self.stream.write(memoryview(self.buffer)[:self.position]) != self.position:
                raise OSError("Ham ölçüm kaydı kısmen yazıldı.")
            self.position = 0
        self.stream.flush()


def read_records(path, recipes):
    for ordinal, recipe, *values in RECORD.iter_unpack(path.read_bytes()):
        work = recipes[recipe]
        yield ordinal, work.kind, work.name, {name: duration for name, duration in zip(TIMINGS, values, strict=True) if duration >= 0}
