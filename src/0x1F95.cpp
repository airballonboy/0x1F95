#include "codegen.h"
#include "parser.h"
#include <string>
#include <print>
#include <tokenizer.h>

int main(int argc, char** argv) {
    if (argc < 2) {
        std::println(stderr, "[Error] no given file to assemble");
        exit(1);
    }
    std::string file = argv[1];
    Tokenizer tokenizer(file);
    Parser parser(tokenizer);

    auto prog = parser.parse();
    for (auto& inst : prog.insts) {
        std::println("{}", printableToken.at(inst.token_type));
    }
    CodeGen codegen = CodeGen(prog);
    codegen.generate("./output.o");

    //while (!tokenizer.expectCurrent(TokenType::EndOfFile)) {
    //    Loc loc = tokenizer.currentToken->loc;
    //    std::println("{}:{}:{}, {}", loc.inputPath, loc.line, loc.offset, printableToken.at(tokenizer.currentToken->type));
    //    tokenizer.getNext();
    //}
}
