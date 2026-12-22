#include "parser.h"
#include <print>

#define m_tkn m_tokenizer->currentToken

bool is_instruction(Token tkn) {
    return INSTRUCTIONS.contains(tkn.string_value);
}

Instruction Parser::parseInstruction()
{
    // TODO: add an if statment that seperates each kind of instrution and if the function accepts reg or two reg expect them from the tokenizer

    Instruction instObj{};
    std ::string inst = m_tkn->string_value;

    // 1) Instructions without operands
    if (INST_NO_OPERAND.contains(inst))
    {
        instObj.type=InstType::NoOperand;
        instObj.lhs.type=None;
        instObj.rhs.type=None;

        m_tokenizer->getNext();
    }

    // 2) Instructions with one Register
    else if(INST_ONE_REG.contains(inst)){

        instObj.type=InstType::OneReg;

        m_tokenizer->getNext();

        if (!m_tokenizer->expectCurrent(registers))
        {
            std::println(stderr,"[Error]ExpectedRegister");
            exit(1);
        }
        instObj.lhs.type=Reg;
        instObj.rhs.type=None;

        m_tokenizer->getNext();


    }

    // 3) Instructions wit two Registers
    else if (INST_TWO_REG.contains(inst))
    {
        instObj.type=InstType::TwoReg;


        // check for the first register
        m_tokenizer->getNext();

        if (!m_tokenizer->expectCurrent(registers))
        {
            std::println(stedrr,"[Error]ExpectedFirstRegister");
            exit(1);
        }
        instObj.lhs.type=Reg;

        // check or the comma
        m_tokenizer->getNext();

        if (!m_tokenizer->expectCurrent(TokenType::Comma))
        {
            std::println(stedrr,"[Error]ExpectedComma");
            exit(1);
        }

        // check for the second register
        m_tokenizer->getNext();

        if (!m_tokenizer->expectCurrent(registers))
        {
            std::println(stedrr,"[Error]ExpectedSecondRegister");
            exit(1);
        }

        instObj.rhs.type=Reg;

        // Move to to the next token
        m_tokenizer->getNext();
    }

    else
    {
        std::println(stedrr,"[Error]Instruction {} is not found yet",inst);
        exit(1);
       }

       return instObj;
    

    }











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


    }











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
