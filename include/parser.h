#pragma once
#include "tokenizer.h"
#include "program.h"


class Parser {
public:
    Parser(Tokenizer& _tokenizer) : m_tokenizer(&_tokenizer) {}
    Program     parse();
    Instruction parseInstruction();
private:
    Tokenizer* m_tokenizer = nullptr;
};
