#pragma once
#include <string>
#include <unordered_map>

enum class TokenType {
    // Registers
    Reg_A,
    Reg_B,
    Reg_C,
    Reg_D,
    Reg_E,
    Reg_H,
    Reg_L,
    Reg_M,

    // Data Transfer
    Inst_MOV,
    Inst_MVI,
    Inst_LXI,
    Inst_LDA,
    Inst_STA,
    Inst_LHLD,
    Inst_SHLD,
    Inst_LDAX,
    Inst_STAX,
    Inst_XCHG,

    // Arithmetic
    Inst_ADD,
    Inst_ADI,
    Inst_ADC,
    Inst_ACI,
    Inst_SUB,
    Inst_SUI,
    Inst_SBB,
    Inst_SBI,
    Inst_INR,
    Inst_DCR,
    Inst_INX,
    Inst_DCX,
    Inst_DAD,
    Inst_DAA,

//    // Logical & Rotate
//    Inst_ANA,
//    Inst_ANI,
//    Inst_ORA,
//    Inst_ORI,
//    Inst_XRA,
//    Inst_XRI,
//    Inst_CMP,
//    Inst_CPI,
//    Inst_RLC,
//    Inst_RRC,
//    Inst_RAL,
//    Inst_RAR,
//    Inst_CMA,
//    Inst_CMC,
//    Inst_STC,
//
//    // Jumps
//    Inst_JMP,
//    Inst_JC,
//    Inst_JNC,
//    Inst_JZ,
//    Inst_JNZ,
//    Inst_JP,
//    Inst_JM,
//    Inst_JPE,
//    Inst_JPO,
//    Inst_PCHL,
//
//    // Calls
//    Inst_CALL,
//    Inst_CC,
//    Inst_CNC,
//    Inst_CZ,
//    Inst_CNZ,
//    Inst_CP,
//    Inst_CM,
//    Inst_CPE,
//    Inst_CPO,
//    Inst_RST,

    // Returns
    Inst_RET,
    Inst_RC,
    Inst_RNC,
    Inst_RZ,
    Inst_RNZ,
    Inst_RP,
    Inst_RM,
    Inst_RPE,
    Inst_RPO,

    // Stack, I/O & Control
    Inst_PUSH,
    Inst_POP,
    Inst_XTHL,
    Inst_SPHL,
    Inst_IN,
    Inst_OUT,
    Inst_NOP,
    Inst_HLT,
    Inst_DI,
    Inst_EI,
    Inst_RIM,
    Inst_SIM,

    IntLit,
    Quote,
    ID,
    Colon,
    Comma,
    SemiColon,
    Sub, 
    OParen,
    CParen,
    Mul,
    Minus,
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
    {"'"  , TokenType::Quote},
    {","  , TokenType::Comma}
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
//    {"SP", TokenType::Reg_SP},
//    {"PSW", TokenType::Reg_PSW},
};

static const std::unordered_map<std::string, TokenType> INSTRUCTIONS = {
    // Data Transfer
    {"MOV",  TokenType::Inst_MOV},
    {"MVI",  TokenType::Inst_MVI},
    {"LXI",  TokenType::Inst_LXI},
    {"LDA",  TokenType::Inst_LDA},
    {"STA",  TokenType::Inst_STA},
    {"LHLD", TokenType::Inst_LHLD},
    {"SHLD", TokenType::Inst_SHLD},
    {"LDAX", TokenType::Inst_LDAX},
    {"STAX", TokenType::Inst_STAX},
    {"XCHG", TokenType::Inst_XCHG},

    // Arithmetic
    {"ADD",  TokenType::Inst_ADD},
    {"ADI",  TokenType::Inst_ADI},
    {"ADC",  TokenType::Inst_ADC},
    {"ACI",  TokenType::Inst_ACI},
    {"SUB",  TokenType::Inst_SUB},
    {"SUI",  TokenType::Inst_SUI},
    {"SBB",  TokenType::Inst_SBB},
    {"SBI",  TokenType::Inst_SBI},
    {"INR",  TokenType::Inst_INR},
    {"DCR",  TokenType::Inst_DCR},
    {"INX",  TokenType::Inst_INX},
    {"DCX",  TokenType::Inst_DCX},
    {"DAD",  TokenType::Inst_DAD},
    {"DAA",  TokenType::Inst_DAA},

//    // Logical & Rotate
//    {"ANA",  TokenType::Inst_ANA},
//    {"ANI",  TokenType::Inst_ANI},
//    {"ORA",  TokenType::Inst_ORA},
//    {"ORI",  TokenType::Inst_ORI},
//    {"XRA",  TokenType::Inst_XRA},
//    {"XRI",  TokenType::Inst_XRI},
//    {"CMP",  TokenType::Inst_CMP},
//    {"CPI",  TokenType::Inst_CPI},
//    {"RLC",  TokenType::Inst_RLC},
//    {"RRC",  TokenType::Inst_RRC},
//    {"RAL",  TokenType::Inst_RAL},
//    {"RAR",  TokenType::Inst_RAR},
//    {"CMA",  TokenType::Inst_CMA},
//    {"CMC",  TokenType::Inst_CMC},
//    {"STC",  TokenType::Inst_STC},
//
//    // Jumps
//    {"JMP",  TokenType::Inst_JMP},
//    {"JC",   TokenType::Inst_JC},
//    {"JNC",  TokenType::Inst_JNC},
//    {"JZ",   TokenType::Inst_JZ},
//    {"JNZ",  TokenType::Inst_JNZ},
//    {"JP",   TokenType::Inst_JP},
//    {"JM",   TokenType::Inst_JM},
//    {"JPE",  TokenType::Inst_JPE},
//    {"JPO",  TokenType::Inst_JPO},
//    {"PCHL", TokenType::Inst_PCHL},
//
//    // Calls
//    {"CALL", TokenType::Inst_CALL},
//    {"CC",   TokenType::Inst_CC},
//    {"CNC",  TokenType::Inst_CNC},
//    {"CZ",   TokenType::Inst_CZ},
//    {"CNZ",  TokenType::Inst_CNZ},
//    {"CP",   TokenType::Inst_CP},
//    {"CM",   TokenType::Inst_CM},
//    {"CPE",  TokenType::Inst_CPE},
//    {"CPO",  TokenType::Inst_CPO},
//    {"RST",  TokenType::Inst_RST},

    // Returns
    {"RET",  TokenType::Inst_RET},
    {"RC",   TokenType::Inst_RC},
    {"RNC",  TokenType::Inst_RNC},
    {"RZ",   TokenType::Inst_RZ},
    {"RNZ",  TokenType::Inst_RNZ},
    {"RP",   TokenType::Inst_RP},
    {"RM",   TokenType::Inst_RM},
    {"RPE",  TokenType::Inst_RPE},
    {"RPO",  TokenType::Inst_RPO},

    // Stack, I/O & Control
    {"PUSH", TokenType::Inst_PUSH},
    {"POP",  TokenType::Inst_POP},
    {"XTHL", TokenType::Inst_XTHL},
    {"SPHL", TokenType::Inst_SPHL},
    {"IN",   TokenType::Inst_IN},
    {"OUT",  TokenType::Inst_OUT},
    {"NOP",  TokenType::Inst_NOP},
    {"HLT",  TokenType::Inst_HLT},
    {"DI",   TokenType::Inst_DI},
    {"EI",   TokenType::Inst_EI},
    {"RIM",  TokenType::Inst_RIM},
    {"SIM",  TokenType::Inst_SIM},
};

static const std::unordered_map<TokenType, std::string> printableToken = {
    // Registers
    {TokenType::Reg_A, "A"},
    {TokenType::Reg_B, "B"},
    {TokenType::Reg_C, "C"},
    {TokenType::Reg_D, "D"},
    {TokenType::Reg_E, "E"},
    {TokenType::Reg_H, "H"},
    {TokenType::Reg_L, "L"},
    {TokenType::Reg_M, "M"},
//    {TokenType::Reg_SP, "SP"},
//    {TokenType::Reg_PSW, "PSW"},
    // Data Transfer
    {TokenType::Inst_MOV,  "MOV"},
    {TokenType::Inst_MVI,  "MVI"},
    {TokenType::Inst_LXI,  "LXI"},
    {TokenType::Inst_LDA,  "LDA"},
    {TokenType::Inst_STA,  "STA"},
    {TokenType::Inst_LHLD, "LHLD"},
    {TokenType::Inst_SHLD, "SHLD"},
    {TokenType::Inst_LDAX, "LDAX"},
    {TokenType::Inst_STAX, "STAX"},
    {TokenType::Inst_XCHG, "XCHG"},

    // Arithmetic
    {TokenType::Inst_ADD,  "ADD"},
    {TokenType::Inst_ADI,  "ADI"},
    {TokenType::Inst_ADC,  "ADC"},
    {TokenType::Inst_ACI,  "ACI"},
    {TokenType::Inst_SUB,  "SUB"},
    {TokenType::Inst_SUI,  "SUI"},
    {TokenType::Inst_SBB,  "SBB"},
    {TokenType::Inst_SBI,  "SBI"},
    {TokenType::Inst_INR,  "INR"},
    {TokenType::Inst_DCR,  "DCR"},
    {TokenType::Inst_INX,  "INX"},
    {TokenType::Inst_DCX,  "DCX"},
    {TokenType::Inst_DAD,  "DAD"},
    {TokenType::Inst_DAA,  "DAA"},

//    // Logical & Rotate
//    {TokenType::Inst_ANA,  "ANA"},
//    {TokenType::Inst_ANI,  "ANI"},
//    {TokenType::Inst_ORA,  "ORA"},
//    {TokenType::Inst_ORI,  "ORI"},
//    {TokenType::Inst_XRA,  "XRA"},
//    {TokenType::Inst_XRI,  "XRI"},
//    {TokenType::Inst_CMP,  "CMP"},
//    {TokenType::Inst_CPI,  "CPI"},
//    {TokenType::Inst_RLC,  "RLC"},
//    {TokenType::Inst_RRC,  "RRC"},
//    {TokenType::Inst_RAL,  "RAL"},
//    {TokenType::Inst_RAR,  "RAR"},
//    {TokenType::Inst_CMA,  "CMA"},
//    {TokenType::Inst_CMC,  "CMC"},
//    {TokenType::Inst_STC,  "STC"},
//
//    // Jumps
//    {TokenType::Inst_JMP,  "JMP"},
//    {TokenType::Inst_JC,   "JC"},
//    {TokenType::Inst_JNC,  "JNC"},
//    {TokenType::Inst_JZ,   "JZ"},
//    {TokenType::Inst_JNZ,  "JNZ"},
//    {TokenType::Inst_JP,   "JP"},
//    {TokenType::Inst_JM,   "JM"},
//    {TokenType::Inst_JPE,  "JPE"},
//    {TokenType::Inst_JPO,  "JPO"},
//    {TokenType::Inst_PCHL, "PCHL"},
//
//    // Calls
//    {TokenType::Inst_CALL, "CALL"},
//    {TokenType::Inst_CC,   "CC"},
//    {TokenType::Inst_CNC,  "CNC"},
//    {TokenType::Inst_CZ,   "CZ"},
//    {TokenType::Inst_CNZ,  "CNZ"},
//    {TokenType::Inst_CP,   "CP"},
//    {TokenType::Inst_CM,   "CM"},
//    {TokenType::Inst_CPE,  "CPE"},
//    {TokenType::Inst_CPO,  "CPO"},
//    {TokenType::Inst_RST,  "RST"},

    // Returns
    {TokenType::Inst_RET,  "RET"},
    {TokenType::Inst_RC,   "RC"},
    {TokenType::Inst_RNC,  "RNC"},
    {TokenType::Inst_RZ,   "RZ"},
    {TokenType::Inst_RNZ,  "RNZ"},
    {TokenType::Inst_RP,   "RP"},
    {TokenType::Inst_RM,   "RM"},
    {TokenType::Inst_RPE,  "RPE"},
    {TokenType::Inst_RPO,  "RPO"},

    // Stack, I/O & Control
    {TokenType::Inst_PUSH, "PUSH"},
    {TokenType::Inst_POP,  "POP"},
    {TokenType::Inst_XTHL, "XTHL"},
    {TokenType::Inst_SPHL, "SPHL"},
    {TokenType::Inst_IN,   "IN"},
    {TokenType::Inst_OUT,  "OUT"},
    {TokenType::Inst_NOP,  "NOP"},
    {TokenType::Inst_HLT,  "HLT"},
    {TokenType::Inst_DI,   "DI"},
    {TokenType::Inst_EI,   "EI"},
    {TokenType::Inst_RIM,  "RIM"},
    {TokenType::Inst_SIM,  "SIM"},

    {TokenType::IntLit, "IntLit"},
    {TokenType::Quote, "Quote"},
    {TokenType::ID, "ID"},
    {TokenType::Colon, "Colon"},
    {TokenType::SemiColon, "SemiColon"},
    {TokenType::Sub, "Sub"}, 
    {TokenType::OParen, "OParen"},
    {TokenType::CParen, "CParen"},
    {TokenType::Mul, "Mul"},
    {TokenType::Minus, "Minus"},
    {TokenType::Comma, "Comma"},
    {TokenType::EndOfFile, "EndOfFile"},
};
