import re

from .instructions import Instruction, Op

REGISTER_COUNT = 10
REGISTER_PATTERN = re.compile(r"R([0-9]+)$", re.IGNORECASE)

# Checks if the input starts with R, is followed by digits 1-9, and extracts the number.
def _register(token: str) -> int:
    match = REGISTER_PATTERN.fullmatch(token.strip())
    if match is None:
        raise ValueError(f"expected a register such as R1, got '{token}'")
    number = int(match.group(1))
    if not 0 <= number < REGISTER_COUNT:
        raise ValueError(f"register out of range: {token}")
    return number

# Treats commas and parentheses as whitespace.
# Checks if opcode has three register operands.
# Ex: MUL R1 R2 R3 returns, Instruction(Op.MUL, destination=1, source_1=2, source_2=3)
def parse_instruction(line: str) -> Instruction:
    parts = line.split()
    if not parts:
        raise ValueError("empty instruction")
    try:
        op = Op(parts[0].upper())
    except ValueError as error:
        raise ValueError(f"unknown opcode: {parts[0]}") from error

    try:
        if len(parts) != 4:
            raise ValueError(f"{op.value} syntax is: {op.value} destination, source1, source2")
        return Instruction(
            op,
            destination=_register(parts[1]),
            source_1=_register(parts[2]),
            source_2=_register(parts[3]),
        )
    except ValueError as error:
        if str(error).startswith(("ADD syntax", "SUB syntax", "MUL syntax", "DIV syntax")):
            raise
        raise ValueError(f"invalid {op.value} instruction: {error}") from error

# Returns the list of instructions, raising a ValueError if any instruction is invalid.
# Ex: parse_program("MUL R1 R2 R3\nADD R4 R5 R6") returns 
# [Instruction(Op.MUL, destination=1, source_1=2, source_2=3), Instruction(Op.ADD, destination=4, source_1=5, source_2=6)]
def parse_program(text: str) -> list[Instruction]:
    program = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            try:
                program.append(parse_instruction(line))
            except ValueError as error:
                raise ValueError(f"line {line_number}: {error}") from error
    if not program:
        raise ValueError("program must contain at least one instruction")
    return program
