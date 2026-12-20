#pragma once
#include <string>
#include <unordered_map>

enum class TokenType {
    Reg_A,
    Reg_B,
    Reg_C,
    Reg_D,
    Reg_E,
    Reg_H,
    Reg_L,
    Reg_M,
    Reg_SP,
    Reg_PSW,
    Instruction,
    IntLit,
    ID,
    Colon,
    SemiColon,
    Sub, 
    OParen,
    CParen,
    Mul,
    Minus,
    Mov,
    EndOfFile
};

class Loc {
public:
    size_t line   = 1;
    size_t offset = 1;
    std::string inputPath;
};


class Token {
public:
    TokenType type;
    Loc loc;
    int8_t int_value;
    std::string string_value;
};

static const std::unordered_map<std::string, TokenType> PUNCTUATION = {
    {"("  , TokenType::OParen},
    {")"  , TokenType::CParen},
    {";"  , TokenType::SemiColon},
    {":"  , TokenType::Colon},
    {"-"  , TokenType::Minus},
    {"*"  , TokenType::Mul},
};
static const std::unordered_map<std::string, TokenType> REGISTERS = {
    {"A", TokenType::Reg_A},
    {"B", TokenType::Reg_B},
    {"C", TokenType::Reg_C},
    {"D", TokenType::Reg_D},
    {"E", TokenType::Reg_E},
    {"H", TokenType::Reg_H},
    {"L", TokenType::Reg_L},
    {"M", TokenType::Reg_M},
    {"SP", TokenType::Reg_SP},
    {"PSW", TokenType::Reg_PSW},
};


static const std::unordered_map<TokenType, std::string> printableToken = {
    // Terminal
    {TokenType::Reg_A, "A"},
    {TokenType::Reg_B, "B"},
    {TokenType::Reg_C, "C"},
    {TokenType::Reg_D, "D"},
    {TokenType::Reg_E, "E"},
    {TokenType::Reg_H, "H"},
    {TokenType::Reg_L, "L"},
    {TokenType::Reg_M, "M"},
    {TokenType::Reg_SP, "SP"},
    {TokenType::Reg_PSW, "PSW"},
    {TokenType::Instruction, "Instruction"},
    {TokenType::IntLit, "IntLit"},
    {TokenType::ID, "ID"},
    {TokenType::Colon, "Colon"},
    {TokenType::SemiColon, "SemiColon"},
    {TokenType::Sub, "Sub"}, 
    {TokenType::OParen, "OParen"},
    {TokenType::CParen, "CParen"},
    {TokenType::Mul, "Mul"},
    {TokenType::Minus, "Minus"},
    {TokenType::Mov, "Mov"},
    {TokenType::EndOfFile, "EndOfFile"},
};
