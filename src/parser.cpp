#include "parser.h"
#include <print>

#define m_tkn m_tokenizer->currentToken

bool is_instruction(Token tkn) {
    return INSTRUCTIONS.contains(tkn.string_value);
}

Instruction Parser::parseInstruction()
{
    // TODO: add an if statment that seperates each kind of instrution and if the function accepts reg or two reg expect them from the tokenizer

    Instruction inst{};
    Token inst_tkn = *m_tkn;
    inst.token_type = inst_tkn.type;

    // 1) Instructions without operands
    if (INST_NO_OPERAND.contains(inst_tkn.type)) {
        inst.type = InstType::NoOperand;
        inst.lhs.type = None;
        inst.rhs.type = None;

        m_tokenizer->getNext();
    // 2) Instructions with one Register
    } else if(INST_ONE_REG.contains(inst_tkn.type)) {
        inst.type=InstType::OneReg;
        inst.lhs.type=Reg;
        inst.rhs.type=None;

        m_tokenizer->getNext();
        if (!REGISTERS.contains(m_tkn->string_value)) {
            std::println(stderr,"[Error] Expected a Register");
            exit(1);
        }
        inst.lhs.opcode = REG_CODES.at(m_tkn->string_value);

        m_tokenizer->getNext();
    // 3) Instructions wit two Registers
    } else if (INST_TWO_REG.contains(inst_tkn.type)) {
        inst.type = InstType::TwoReg;

        inst.lhs.type = Reg;
        inst.rhs.type = Reg;

        // check for the first register
        m_tokenizer->getNext();
        if (!REGISTERS.contains(m_tkn->string_value)) {
            std::println(stderr,"[Error] Expected a Register");
            exit(1);
        }
        inst.lhs.opcode = REG_CODES.at(m_tkn->string_value);

        // check or the comma
        if (!m_tokenizer->getAndExpectNext(TokenType::Comma)) {
            std::println(stderr,"[Error] Expected a Comma");
            exit(1);
        }

        // check for the second register
        m_tokenizer->getNext();
        if (!REGISTERS.contains(m_tkn->string_value)) {
            std::println(stderr,"[Error] Expected a Second Register");
            exit(1);
        }
        inst.rhs.opcode = REG_CODES.at(m_tkn->string_value);


        // Move to to the next token
        m_tokenizer->getNext();
    } else {
        std::println(stderr,"[Error] Instruction {} is not supported yet",inst_tkn.string_value);
        exit(1);
    }

   return inst;
}


Program Parser::parse() {
    Program program;
    while (m_tkn->type != TokenType::EndOfFile) {
        if (is_instruction(*m_tkn)) {
            program.insts.push_back(parseInstruction());
        } else if (m_tkn->type == TokenType::ID) {
            if (!m_tokenizer->getAndExpectNext(TokenType::Colon))
                std::println("Expected Token `:` but got {}", printableToken.at(m_tkn->type));
            program.insts.push_back(Instruction{InstType::Label, TokenType::ID});
            m_tokenizer->getNext();
        } else {
            std::println(stderr, "[Error] Unknown Top-Level Token of type `{}`", printableToken.at(m_tkn->type));
            exit(1);
        }
    }
    return program;
}
