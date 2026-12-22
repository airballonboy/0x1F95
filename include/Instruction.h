#pragma once

#include <cstdint>
#include <iostream>
#include <map>

enum OperandType {
    None,
    Reg,
    Rp,
    imm8
};

class InstData {
public:
    OperandType operand_1;
    OperandType operand_2;
    uint8_t size;
    uint8_t opcode;
};

const std::map<std::string, uint8_t> REG_CODES = {
    {"B", 0b000},
    {"C", 0b001},
    {"D", 0b010},
    {"E", 0b011},
    {"H", 0b100},
    {"L", 0b101},
    {"M", 0b110},
    {"A", 0b111}
};

const std::map<std::string, uint8_t> RP_CODES = {
    {"B", 0b000},
    {"D", 0b001},
    {"SP", 0b010}
};

const std::map<std::string, InstData> INST_NO_OPERAND = {
    // 1-byte instructions that require no operands
    {"CMA",{None, None, 1, 0x2F}},
    {"CMC", {None, None, 1, 0x3F}},
    {"DAA", {None, None, 1, 0x27}},
    {"DI", {None, None, 1, 0xF3}},
    {"EI", {None, None, 1, 0xFB}},
    {"HLT", {None, None, 1, 0x76}},
    {"NOP", {None, None, 1, 0x00}},
    {"PCHL", {None, None, 1, 0xE9}},
    {"RAL", {None, None, 1, 0x17}},
    {"RAR", {None, None, 1, 0x1F}},
    {"RC", {None, None, 1, 0xD8}},
    {"RET", {None, None, 1, 0xC9}},
    {"RIM", {None, None, 1, 0x20}},
    {"RLC", {None, None, 1, 0x07}},
    {"RM", {None, None, 1, 0xF8}},
    {"RNC", {None, None, 1, 0xD0}},
    {"RNZ", {None, None, 1, 0xC0}},
    {"RP", {None, None, 1, 0xF0}},
    {"RPE", {None, None, 1, 0xE8}},
    {"RPO", {None, None, 1, 0xE0}},
    {"RRC", {None, None, 1, 0x0F}},
    {"RZ", {None, None, 1, 0xC8}},
    {"STC", {None, None, 1, 0x37}},
    {"XCHG", {None, None, 1, 0xEB}},
    {"XTHL", {None, None, 1, 0xE3}}
};

const std::map<std::string, InstData> INST_ONE_REG = {
    // 1-byte instructions that require one register
    {"ADC", {Reg, None, 1, 0x88}},
    {"ADD", {Reg, None, 1, 0x80}},
    {"ANA", {Reg, None, 1, 0xA0}},
    {"CMP", {Reg, None, 1, 0xB8}},
    {"DCR", {Reg, None, 1, 0x05}},
    {"INR", {Reg, None, 1, 0x04}},
    {"ORA", {Reg, None, 1, 0xB0}},
    {"SBB", {Reg, None, 1, 0x98}},
    {"SUB", {Reg, None, 1, 0x90}},
    {"XRA", {Reg, None, 1, 0xA8}}
};

const std::map<std::string, InstData> INST_TWO_REG = {
    {"MOV", {Reg, Reg, 1, 0x40}},
};


// MOV > 01 DDD SSS (ENCODING PATTERN)

enum class InstType {
    NoOperand,
    OneReg,
    TwoReg,
    Label,
    Pair,
    Imm,
    Address,
    Data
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
