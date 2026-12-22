#include "parser.h"
#include <print>

#define m_tkn m_tokenizer->currentToken

bool is_instruction(Token tkn) {
    return INSTRUCTIONS.contains(tkn.string_value);
}

Instruction Parser::parseInstruction() {
    // TODO: add an if statment that seperates each kind of instrution and if the function accepts reg or two reg expect them from the tokenizer
}
Program Parser::parse() {
    Program program;
    while (m_tkn->type != TokenType::EndOfFile) {
        if (is_instruction(*m_tkn)) {
            parseInstruction();
        } else if (m_tkn->type == TokenType::ID) {
            if (!m_tokenizer->getAndExpectNext(TokenType::Colon))
                std::println("Expected Token `:` but got {}", printableToken.at(m_tkn->type));
            program.insts.push_back(Instruction(InstType::Label));
            m_tokenizer->getNext();
        } else {
            std::println(stderr, "[Error] Unknown Top-Level Token of type `{}`", printableToken.at(m_tkn->type));
            exit(1);
        }
    }
    return program;
}
