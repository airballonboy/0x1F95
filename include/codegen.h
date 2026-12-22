#pragma once
#include "program.h"
#include <string>

class CodeGen {
public:
    CodeGen(Program& _prog) : prog(&_prog) {};
    void generate();
    void generateInstruction(Instruction inst);
    Program* prog;
private:
    std::string m_output;
};
