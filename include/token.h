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
    {TokenType::EndOfFile  ,"end of file"},
    {TokenType::IntLit     ,"integer literal"},
    // Puncts
    {TokenType::OParen     ,"`(`"},
    {TokenType::CParen     ,"`)`"},
    {TokenType::Mul        ,"`*`"},
    {TokenType::Minus      ,"`-`"},
    // Keyword
    {TokenType::Mov        ,"keyword `MOV`"},
};
