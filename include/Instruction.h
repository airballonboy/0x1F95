#pragma once

enum class InstType {
    Label,
};
enum OperandType {
    None,
    Reg
};
class Operand {
public:
    OperandType type;
};
class Instruction {
public:
    InstType type;
    Operand lhs;
    Operand rhs;
};
