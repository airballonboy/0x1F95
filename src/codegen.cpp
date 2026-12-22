#include "codegen.h"
#include <print>

void CodeGen::generateInstruction(Instruction inst) {
    switch (inst.type) {
        case InstType::NoOperand: {
            m_output.append(std::format("{:x}", INST_NO_OPERAND.at(inst.token_type).opcode));
        }break;
        case InstType::OneReg: {
            uint8_t opcode = (INST_ONE_REG.at(inst.token_type).opcode << 3) + inst.lhs.opcode;
            m_output.append(std::format("{:x}", opcode));
        }break;
        case InstType::TwoReg: {
            uint8_t opcode = (INST_TWO_REG.at(inst.token_type).opcode << 6) + (inst.lhs.opcode << 3) + (inst.rhs.opcode);
            m_output.append(std::format("{:x}", opcode));
        }break;
        case InstType::Imm: {
            m_output.append(std::format("{:x}", INST_IMMEDIATE.at(inst.token_type).opcode));
            m_output.append(std::format("{:x}", inst.lhs.int_value));
        }break;
        case InstType::RegImm: {
            uint8_t opcode = INST_REG_IMM.at(inst.token_type).opcode | (inst.lhs.opcode << 3);
            m_output.append(std::format("{:x}", opcode));
            m_output.append(std::format("{:x}", inst.rhs.int_value));
        }break;
    }
}
void CodeGen::generate() {
    for (auto& inst : prog->insts) {
        generateInstruction(inst);
    }
    std::println("Output binary:");
    std::println("0x{}", m_output);
}
