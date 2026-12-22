#pragma once

#include "token.h"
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
    uint8_t opcode;
};

class Instruction {
public:
    InstType type;
    TokenType token_type;
    Operand lhs = Operand(None);
    Operand rhs = Operand(None);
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

const std::map<TokenType, InstData> INST_NO_OPERAND = {
    // -------- 1-BYTE instructions with no operands --------
//    {TokenType::Inst_CMA,{None, None, 1, 0x2F}},
//    {TokenType::Inst_CMC, {None, None, 1, 0x3F}},
    {TokenType::Inst_DAA, {None, None, 1, 0b00100111}},
    {TokenType::Inst_DI, {None, None, 1, 0b11110011}},
    {TokenType::Inst_EI, {None, None, 1, 0b11111011}},
    {TokenType::Inst_HLT, {None, None, 1, 0b01110110}},
    {TokenType::Inst_NOP, {None, None, 1, 0b00000000}},
//    {TokenType::Inst_PCHL, {None, None, 1, 0xE9}},
//    {TokenType::Inst_RAL, {None, None, 1, 0x17}},
//    {TokenType::Inst_RAR, {None, None, 1, 0x1F}},
    {TokenType::Inst_RC, {None, None, 1, 0b11011000}},
    {TokenType::Inst_RET, {None, None, 1, 0b11001001}},
    {TokenType::Inst_RIM, {None, None, 1, 0b00100000}},
//    {TokenType::Inst_RLC, {None, None, 1, 0x07}},
    {TokenType::Inst_RM, {None, None, 1, 0b11111000}},
    {TokenType::Inst_RNC, {None, None, 1, 0b11010000}},
    {TokenType::Inst_RNZ, {None, None, 1, 0b11000000}},
    {TokenType::Inst_RP, {None, None, 1, 0b11110000}},
    {TokenType::Inst_RPE, {None, None, 1, 0b11101000}},
    {TokenType::Inst_RPO, {None, None, 1, 0b11100000}},
//    {TokenType::Inst_RRC, {None, None, 1, 0x0F}},
    {TokenType::Inst_RZ, {None, None, 1, 0b11001000}},
//    {TokenType::Inst_STC, {None, None, 1, 0x37}},
    {TokenType::Inst_XCHG, {None, None, 1, 0b11101011}},
    {TokenType::Inst_XTHL, {None, None, 1, 0b11100011}}
};
// -------- 1-BYTE instructions with one register --------
const std::map<TokenType, InstData> INST_ONE_REG = {
    {TokenType::Inst_ADC, {Reg, None, 1, 0b10001}},
    {TokenType::Inst_ADD, {Reg, None, 1, 0b10000}},
//   {TokenType::Inst_ANA, {Reg, None, 1, 0xA0}},
//   {TokenType::Inst_CMP, {Reg, None, 1, 0xB8}},
    {TokenType::Inst_DCR, {Reg, None, 1, 0b00}},
    {TokenType::Inst_INR, {Reg, None, 1, 0b00}},
//   {TokenType::Inst_ORA, {Reg, None, 1, 0xB0}},
    {TokenType::Inst_SBB, {Reg, None, 1, 0b10011}},
    {TokenType::Inst_SUB, {Reg, None, 1, 0b10010}},
//   {TokenType::Inst_XRA, {Reg, None, 1, 0xA8}}
};
// -------- 1-BYTE instructions with two registers --------
const std::map<TokenType, InstData> INST_TWO_REG = {
    {TokenType::Inst_MOV, {Reg, Reg, 1, 0b01}}
};

// -------- 2-BYTE instructions with immediate --------
const std::map<std::string, InstData> INST_IMMEDIATE {
    {"MVI",  {Reg,  imm8, 2, 0b00000110}}, // SHIFT Reg << 3, (parser should expect Reg at bits 3,4,5)
    {"ADI",  {imm8, None, 2, 0b11000110}},
    {"ACI",  {imm8, None, 2, 0b11001110}},
    {"SUI",  {imm8, None, 2, 0b11010110}},
    {"SBI",  {imm8, None, 2, 0b11011110}},
    {"ANI",  {imm8, None, 2, 0b11100110}},
    {"XRI",  {imm8, None, 2, 0b11101110}},
    {"ORI",  {imm8, None, 2, 0b11110110}},
    {"CPI",  {imm8, None, 2, 0b11111110}},
    {"IN",   {imm8, None, 2, 0b11011011}},
    {"OUT",  {imm8, None, 2, 0b11010011}}
};
