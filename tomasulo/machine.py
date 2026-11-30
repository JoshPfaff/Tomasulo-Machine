from dataclasses import dataclass, field

from .instructions import Instruction, Op


@dataclass
class MachineConfig:
    add_stations: int = 2
    mul_stations: int = 2
    add_units: int = 1
    mul_units: int = 1
    add_latency: int = 2
    sub_latency: int = 2
    mul_latency: int = 10
    div_latency: int = 20
    register_count: int = 10


@dataclass
class Operand:
    value: float = 0.0
    # A tag identifies the reservation station that will produce this value.
    tag: str | None = None
    # Broadcast values become usable on the following cycle.
    available_cycle: int = 0

    def ready(self, cycle: int) -> bool:
        return self.tag is None and self.available_cycle <= cycle


@dataclass
class Station:
    name: str
    kind: str
    busy: bool = False
    instruction_index: int | None = None
    op: Op | None = None
    first: Operand = field(default_factory=Operand)
    second: Operand = field(default_factory=Operand)
    remaining: int = 0
    result: float = 0.0
    executing: bool = False
    available_cycle: int = 0


class Machine:
    def __init__(
        self,
        program: list[Instruction],
        config: MachineConfig | None = None,
        registers: list[float] | None = None,
    ) -> None:
        self.program = program
        self.config = config or MachineConfig()
        if len(program) == 0:
            raise ValueError("program must not be empty")
        if min(
            self.config.add_stations,
            self.config.mul_stations,
            self.config.add_units,
            self.config.mul_units,
        ) < 1:
            raise ValueError("reservation-station and execution-unit counts must be at least 1")
        if min(
            self.config.add_latency,
            self.config.sub_latency,
            self.config.mul_latency,
            self.config.div_latency,
        ) < 1:
            raise ValueError("execution latencies must be at least 1")
        self.registers = list(registers or [float(index) for index in range(self.config.register_count)])
        if len(self.registers) != self.config.register_count:
            raise ValueError("register initialization has the wrong number of values")
        # Register tags implement Tomasulo register renaming and track pending producers.
        self.register_tags: list[str | None] = [None] * self.config.register_count
        self.stations = self._make_stations()
        self.next_instruction = 0
        self.cycle = 0
        self.events: list[str] = []

    # Builds configured nuber of stations (Ex. add/sub1, add/sub2, mul/div1, mul/div2).
    def _make_stations(self) -> list[Station]:
        stations = []
        stations.extend(Station(f"Add/Sub{i}", "add") for i in range(1, self.config.add_stations + 1))
        stations.extend(Station(f"Mul/Div{i}", "mul") for i in range(1, self.config.mul_stations + 1))
        return stations

    # Maps ADD and SUB to the same kind of reservation station and execution unit, and similarly for MUL and DIV.
    def _kind(self, op: Op) -> str:
        if op in (Op.ADD, Op.SUB):
            return "add"
        if op in (Op.MUL, Op.DIV):
            return "mul"
        raise ValueError(f"unsupported operation: {op}")

    # Looks up the configured execution time for one opcode.
    def _latency(self, op: Op) -> int:
        if op == Op.ADD:
            return self.config.add_latency
        if op == Op.SUB:
            return self.config.sub_latency
        if op == Op.MUL:
            return self.config.mul_latency
        return self.config.div_latency

    # Captures the register’s current value and producer tag.
    # If the tag is set, the instruction waits for that producer to broadcast.
    def _operand(self, register: int) -> Operand:
        tag = self.register_tags[register]
        return Operand(self.registers[register], tag)

    # Finds the first station of the right group that is free and eligible for reuse this cycle.
    def _free_station(self, kind: str) -> Station | None:
        return next(
            (
                station
                for station in self.stations
                if station.kind == kind
                and not station.busy
                and station.available_cycle <= self.cycle
            ),
            None,
        )

    # Counts the executing stations in that group and compares the count with the configured unit limit.
    def _execution_units_available(self, kind: str) -> bool:
        limit = self.config.add_units if kind == "add" else self.config.mul_units
        # A station may be ready while all units of its operation class are occupied.
        active = sum(station.executing for station in self.stations if station.kind == kind)
        return active < limit

    # Takes the next instruction in program order, captures its two sources,
    # assigns its station name to the destination register’s tag, and records the issue cycle.
    # If no suitable station is free, the next instruction waits and later instructions cannot skip it.
    def _issue(self) -> None:
        if self.next_instruction >= len(self.program):
            return
        instruction = self.program[self.next_instruction]
        station = self._free_station(self._kind(instruction.op))
        if station is None:
            return
        station.busy = True
        station.instruction_index = self.next_instruction
        station.op = instruction.op
        station.first = self._operand(instruction.source_1)
        station.second = self._operand(instruction.source_2)
        self.register_tags[instruction.destination] = station.name
        instruction.issue = self.cycle
        self.events.append(f"cycle {self.cycle}: issue I{self.next_instruction + 1} -> {station.name}")
        self.next_instruction += 1

    # Checks occupied stations. An instruction dispatches when both operands are ready and a unit is available.
    # Each execution cycle reduces remaining by one. When it reaches zero, the station computes and holds the result.
    def _execute(self) -> None:
        for station in self.stations:
            if not station.busy:
                continue
            if not station.executing:
                if not (
                    station.first.ready(self.cycle)
                    and station.second.ready(self.cycle)
                ):
                    continue
                if not self._execution_units_available(station.kind):
                    continue
                station.executing = True
                station.remaining = self._latency(station.op)
                self.program[station.instruction_index].dispatch = self.cycle
                self.events.append(f"cycle {self.cycle}: dispatch I{station.instruction_index + 1}")
            if station.remaining == 0:
                continue  # Finished executing and waiting to broadcast

            station.remaining -= 1
            if station.remaining != 0:
                continue
            # Results are computed only after the configured execution latency elapses.
            if station.op == Op.ADD:
                station.result = station.first.value + station.second.value
            elif station.op == Op.SUB:
                station.result = station.first.value - station.second.value
            elif station.op == Op.MUL:
                station.result = station.first.value * station.second.value
            elif station.op == Op.DIV:
                if station.second.value == 0:
                    raise ZeroDivisionError(f"division by zero in I{station.instruction_index + 1}")
                station.result = station.first.value / station.second.value

    # Selects one completed station, sends its result to operands waiting for that tag, and records the broadcast cycle. 
    # It updates the destination register only if the register still names that station as its producer. 
    # The station becomes reusable the following cycle.
    def _broadcast(self) -> None:
        completed = next((station for station in self.stations if station.busy and station.executing and station.remaining == 0), None)
        if completed is None:
            return
        # The common data bus broadcasts one completed result per cycle.
        instruction = self.program[completed.instruction_index]
        instruction.broadcast = self.cycle
        destination = instruction.destination
        if self.register_tags[destination] == completed.name:
            # Only the newest producer may write the architectural register.
            self.registers[destination] = completed.result
            self.register_tags[destination] = None
        for station in self.stations:
            if station.first.tag == completed.name:
                station.first = Operand(completed.result, available_cycle=self.cycle + 1)
            if station.second.tag == completed.name:
                station.second = Operand(completed.result, available_cycle=self.cycle + 1)
        self.events.append(f"cycle {self.cycle}: broadcast I{completed.instruction_index + 1} ({completed.result:g})")
        completed.busy = False
        completed.executing = False
        completed.available_cycle = self.cycle + 1
        completed.instruction_index = None
        completed.op = None

    # Advances one cycle at a time, calling _broadcast(), _execute(), then _issue(). 
    # It continues while instructions remain to issue or stations remain busy. 
    # With tracing enabled, it also collects a station snapshot each cycle.
    def run(self, trace: bool = False) -> list[str]:
        output = []
        while self.next_instruction < len(self.program) or any(station.busy for station in self.stations):
            self.cycle += 1
            # This order models the cycle boundary: broadcast, execute, then issue.
            self._broadcast()
            self._execute()
            self._issue()
            if trace:
                output.append(self.state())
        return output

    # Formats one snapshot showing the cycle number and which stations are busy or free.
    def state(self) -> str:
        stations = " ".join(
            f"{station.name}={'busy' if station.busy else 'free'}"
            for station in self.stations
        )
        return f"cycle {self.cycle}: {stations}"
