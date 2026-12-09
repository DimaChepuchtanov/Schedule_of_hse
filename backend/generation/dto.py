from msgspec import Struct, field


class TimeSlot(Struct):
    start_time: str
    end_time: str


class PairSlot(Struct):
    number: int
    time: TimeSlot
