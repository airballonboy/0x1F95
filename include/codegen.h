#pragma once
#include "program.h"
#include <string>

class CodeGen {
public:
    CodeGen(Program& _prog) : prog(&_prog) {};
    void generate(std::string output_path);
    void generateInstruction(Instruction inst);
    Program* prog;
private:
    std::string m_output;
};
