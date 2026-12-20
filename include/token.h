#pragma once
#include <string>
#include <unordered_map>

enum class TokenType {
    Register,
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
static const std::unordered_map<std::string, TokenType> KEYWORDS = {

};


static const std::unordered_map<TokenType, std::string> printableToken = {
    // Terminal
    {TokenType::Register, "Register"},  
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
