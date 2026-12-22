#include "codegen.h"
#include "parser.h"
#include <string>
#include <print>
#include <tokenizer.h>

int main() {
    std::string code = "";
    do {
        std::println("Enter an Assembly line");
        std::cin >> code;

        Tokenizer tokenizer(code);
        Parser parser(tokenizer);

        auto prog = parser.parse();
        for (auto& inst : prog.insts) {
            std::println("{}", printableToken.at(inst.token_type));
        }
        CodeGen codegen = CodeGen(prog);
        codegen.generate();
    } while(code != "EXIT");
}
