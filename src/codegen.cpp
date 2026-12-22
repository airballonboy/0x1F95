#include "codegen.h"
#include <fstream>
#include <print>

void CodeGen::generateInstruction(Instruction inst) {
    if (inst.type == InstType::NoOperand) {
        m_output.append(std::format("{:x}", INST_NO_OPERAND.at(inst.token_type).opcode));
    } else if (inst.type == InstType::OneReg) {
        uint8_t opcode = (INST_ONE_REG.at(inst.token_type).opcode << 3) + inst.lhs.opcode;
        m_output.append(std::format("{:x}", opcode));
    } else if (inst.type == InstType::TwoReg) {
        uint8_t opcode = (INST_TWO_REG.at(inst.token_type).opcode << 6) + (inst.lhs.opcode << 3) + (inst.rhs.opcode);
        m_output.append(std::format("{:x}", opcode));
    }
}
void CodeGen::generate(std::string output_path) {
    for (auto& inst : prog->insts) {
        generateInstruction(inst);
    }
    std::println("{}", m_output);
    // Write the output string to file
    std::ofstream outfile(std::format("{}", output_path));
    std::vector<uint8_t> bytes;
    for (size_t i = 0; i < m_output.length(); i += 2) {
        std::string byteString = m_output.substr(i, 2);
        uint8_t byte = static_cast<uint8_t>(std::stoul(byteString, nullptr, 16));
        bytes.push_back(byte);
    }
    outfile.flush();
    outfile.close();
}
