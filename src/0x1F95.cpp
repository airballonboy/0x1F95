#include "codegen.h"
#include "parser.h"
#include <string>
#include <print>
#include <tokenizer.h>

int main() {
    std::string code = "";
    do {
        std::println("Enter an Assembly line");
        std::getline(std::cin, code);

        Tokenizer tokenizer(code);
        Parser parser(tokenizer);

        auto prog = parser.parse();
        CodeGen codegen = CodeGen(prog);
        codegen.generate();
    } while(code != "EXIT");
}
