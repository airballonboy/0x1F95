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
    {TokenType::Inst_CMA,{None, None, 1, 0x2F}},
    {TokenType::Inst_CMC, {None, None, 1, 0x3F}},
    {TokenType::Inst_DAA, {None, None, 1, 0x27}},
    {TokenType::Inst_DI, {None, None, 1, 0xF3}},
    {TokenType::Inst_EI, {None, None, 1, 0xFB}},
    {TokenType::Inst_HLT, {None, None, 1, 0x76}},
    {TokenType::Inst_NOP, {None, None, 1, 0x00}},
    {TokenType::Inst_PCHL, {None, None, 1, 0xE9}},
    {TokenType::Inst_RAL, {None, None, 1, 0x17}},
    {TokenType::Inst_RAR, {None, None, 1, 0x1F}},
    {TokenType::Inst_RC, {None, None, 1, 0xD8}},
    {TokenType::Inst_RET, {None, None, 1, 0xC9}},
    {TokenType::Inst_RIM, {None, None, 1, 0x20}},
    {TokenType::Inst_RLC, {None, None, 1, 0x07}},
    {TokenType::Inst_RM, {None, None, 1, 0xF8}},
    {TokenType::Inst_RNC, {None, None, 1, 0xD0}},
    {TokenType::Inst_RNZ, {None, None, 1, 0xC0}},
    {TokenType::Inst_RP, {None, None, 1, 0xF0}},
    {TokenType::Inst_RPE, {None, None, 1, 0xE8}},
    {TokenType::Inst_RPO, {None, None, 1, 0xE0}},
    {TokenType::Inst_RRC, {None, None, 1, 0x0F}},
    {TokenType::Inst_RZ, {None, None, 1, 0xC8}},
    {TokenType::Inst_STC, {None, None, 1, 0x37}},
    {TokenType::Inst_XCHG, {None, None, 1, 0xEB}},
    {TokenType::Inst_XTHL, {None, None, 1, 0xE3}}
};
    // -------- 1-BYTE instructions with one register --------
    const std::map<TokenType, InstData> INST_ONE_REG = {
        {TokenType::Inst_ADC, {Reg, None, 1, 0x88}},
        {TokenType::Inst_ADD, {Reg, None, 1, 0b10000}},
        {TokenType::Inst_ANA, {Reg, None, 1, 0xA0}},
        {TokenType::Inst_CMP, {Reg, None, 1, 0xB8}},
        {TokenType::Inst_DCR, {Reg, None, 1, 0x05}},
        {TokenType::Inst_INR, {Reg, None, 1, 0x04}},
        {TokenType::Inst_ORA, {Reg, None, 1, 0xB0}},
        {TokenType::Inst_SBB, {Reg, None, 1, 0x98}},
        {TokenType::Inst_SUB, {Reg, None, 1, 0x90}},
        {TokenType::Inst_XRA, {Reg, None, 1, 0xA8}}
};
    // -------- 1-BYTE instructions with two registers --------
    const std::map<TokenType, InstData> INST_TWO_REG = {
        {TokenType::Inst_MOV, {Reg, Reg, 1, 0b01}}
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
