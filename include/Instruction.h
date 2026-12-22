#pragma once

#include <cstdint>
#include <iostream>
#include <map>
#include <string>

enum OperandType {
    None,
    Reg,
    Rp,
    imm8
};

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

class InstData {
public:
    OperandType operand_1;
    OperandType operand_2;
    uint8_t size;
    uint8_t opcode;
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
    {"B", 0b00},
    {"D", 0b01},
    {"H", 0b10},
    {"SP", 0b11},
    {"PSW", 0b11} // may get removed
};

const std::map<std::string, InstData> INST_NO_OPERAND = {
    // -------- 1-BYTE instructions with no operands --------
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
    // -------- 1-BYTE instructions with one register --------
    const std::map<std::string, InstData> INST_ONE_REG = {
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
    // -------- 1-BYTE instructions with two registers --------
    const std::map<std::string, InstData> INST_TWO_REG = {
        {"MOV", {Reg, Reg, 1, 0x40}}
    };

    // -------- TODO: REST OF INSTRUCTIONS --------

    // -------- 1-BYTE instructions with register pairs --------
    const std::map<std::string, InstData> INST_REG_PAIR {
        {"INX", {Rp, None, 1, 0x03}},
        {"DCX", {Rp, None, 1, 0x0B}},
        {"DAD", {Rp, None, 1, 0x09}}
    };
    // -------- 1-BYTE instruction > Rp with exceptions --------
    const std::map<std::string, InstData> INST_REG_PAIR_EXCEPT {
        {"POP", {Rp, None, 1, 0xC1}},  // Takes B, D, H, PSW (A + F) ONLY
        {"PUSH", {Rp, None, 1, 0xC5}}, // Takes B, D, H, PSW (A + F) ONLY
        // MAKE SURE TO CHECK IF THE OPERAND == SP, return false; ^
        {"STAX", {Rp, None, 1, 0x02}},
        {"LDAX", {Rp, None, 1, 0x0A}}
    };

    // -------- 1-BYTE instruction with one immediate --------
    // -------- 2-BYTE instructions with immediate --------
    const std::map<std::string, InstData> INST_IMMEDIATE {
        {"MVI",  {Reg,  imm8, 2, 0x06}}, // SHIFT Reg << 3, (parser should expect Reg at bits 3,4,5)
        {"ADI",  {imm8, None, 2, 0xC6}},
        {"ACI",  {imm8, None, 2, 0xCE}},
        {"SUI",  {imm8, None, 2, 0xD6}},
        {"SBI",  {imm8, None, 2, 0xDE}},
        {"ANI",  {imm8, None, 2, 0xE6}},
        {"XRI",  {imm8, None, 2, 0xEE}},
        {"ORI",  {imm8, None, 2, 0xF6}},
        {"CPI",  {imm8, None, 2, 0xFE}},
        {"IN",   {imm8, None, 2, 0xDB}},
        {"OUT",  {imm8, None, 2, 0xD3}}
    };